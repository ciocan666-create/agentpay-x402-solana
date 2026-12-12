#!/usr/bin/env python3
"""
AgentPay Markets — reference x402 payment server (Solana USDC).

Reference implementation only: not deployed, no private keys, no funds moved.
Python 3 standard library only — no pip installs needed.

What it does
------------
* GET /v1/crypto/price?symbol=BTC  -> HTTP 402 with x402 v1 Solana USDC terms
  when no X-PAYMENT header is present.
* Same request with a valid X-PAYMENT header -> the payment is verified and
  settled through the PayAI x402 facilitator (which supports Solana mainnet
  on x402 v1), then the live price is returned as JSON.
* --direct mode: instead of the facilitator, verify a submitted Solana
  transaction signature directly against the public Solana RPC
  (getTransaction, jsonParsed). Fallback / testing path only.
* Direct payments are also accepted in facilitator mode when the payload
  has {"scheme": "direct", "signature": "..."} — and, as a manual-test
  convenience, as a query parameter:
  GET /v1/crypto/price?symbol=BTC&payment_signature=<signature>
  This exists so a human can test a payment from a phone browser, which
  cannot set an X-PAYMENT header. The same on-chain checks apply
  (amount, destination, recency, replay protection).

Run:
    python3 server.py            # facilitator mode, port 4021
    python3 server.py --direct   # direct on-chain verification mode

Test (no money moves):
    curl -i localhost:4021/v1/crypto/price?symbol=BTC
    # -> HTTP/1.1 402 Payment Required, JSON body with the Solana terms

    curl -i localhost:4021/v1/crypto/price?symbol=BTC \
         -H "X-PAYMENT: <base64 of a bogus payment payload>"
    # -> HTTP 402 again (payment invalid, no data served)

    curl -i localhost:4021/health
    # -> 200 {"status":"ok", ...}

Security notes
--------------
* The server holds NO wallet and NO private key. It never signs anything.
* Only the owner's PUBLIC receiving address is used, in the open, in the
  402 responses. Never put a seed phrase or private key in this file.
* In facilitator mode the facilitator settles; the server only forwards the
  buyer's signed payload. The facilitator cannot move funds the buyer did
  not authorize.
* Replay protection is in-memory only in this reference code. A production
  deployment must persist settled signatures (and settled payment payloads)
  in a database, or a paid query could be replayed after a restart.
"""

import argparse
import base64
import json
import time
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# --------------------------------------------------------------------------
# Configuration — public values only. Change PAY_TO to be paid yourself.
# --------------------------------------------------------------------------

PAY_TO = "wSUN3w2Jj4daKDtejoS9Xj5z81HeoWZznJvEFeJhkVu"  # owner's Solana wallet
USDC_MINT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"  # USDC on Solana
NETWORK = "solana"  # x402 v1 network id for Solana mainnet
FACILITATOR_URL = "https://facilitator.payai.network"  # settles v1 exact on solana
# Fee payer published by the PayAI facilitator's /supported endpoint
# (checked 2026-12-12). Re-read /supported at deploy time; it can rotate.
FEE_PAYER = "CjNFTjvBhbJJd2B5ePPMHRLx1ELZpa8dwQgGL727eKww"

SOLANA_RPCS = [
    "https://api.mainnet-beta.solana.com",  # public, no key — rate-limited (429) under load
    "https://solana-rpc.publicnode.com",  # public, no key — fallback (verified 2026-12-12)
]
# Kept for backwards compatibility; use SOLANA_RPCS now.
SOLANA_RPC = SOLANA_RPCS[0]
COINGECKO = "https://api.coingecko.com/api/v3/simple/price"  # public, no key

# Price per query, in USDC base units (USDC has 6 decimals: 2000 = $0.002).
PRICE_BASE_UNITS = 2000

# Symbols we serve, mapped to CoinGecko ids. Unknown symbols get a 400 —
# never an invented price.
SYMBOLS = {
    "BTC": "bitcoin",
    "ETH": "ethereum",
    "SOL": "solana",
    "DOGE": "dogecoin",
    "XRP": "ripple",
    "ADA": "cardano",
}

# Settled payments seen by this process (replay protection).
# Persisted to settled.json next to this file so a restart cannot
# re-accept a payment that was already redeemed. The file holds only
# public transaction signatures and payload hashes — no secrets.
SETTLED_SIGNATURES = set()
SETTLED_PAYLOADS = set()

import os
SETTLED_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "settled.json")


def _load_settled():
    try:
        with open(SETTLED_PATH, "r") as fh:
            data = json.load(fh)
        SETTLED_SIGNATURES.update(data.get("signatures", []))
        SETTLED_PAYLOADS.update(data.get("payloads", []))
    except (FileNotFoundError, ValueError, OSError):
        pass


def _save_settled():
    tmp = SETTLED_PATH + ".tmp"
    data = {
        "signatures": sorted(SETTLED_SIGNATURES),
        "payloads": sorted(SETTLED_PAYLOADS),
    }
    with open(tmp, "w") as fh:
        json.dump(data, fh)
    os.replace(tmp, SETTLED_PATH)


_load_settled()


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------

def payment_requirements(resource_url: str) -> dict:
    """The single x402 v1 'accepts' entry for this endpoint (Solana USDC)."""
    return {
        "scheme": "exact",
        "network": NETWORK,
        "maxAmountRequired": str(PRICE_BASE_UNITS),
        "resource": resource_url,
        "description": "Live crypto price in USD — AgentPay Markets",
        "mimeType": "application/json",
        "payTo": PAY_TO,
        "maxTimeoutSeconds": 60,
        "asset": USDC_MINT,
        "extra": {
            "name": "USDC",
            "version": "2",
            "feePayer": FEE_PAYER,
        },
    }


def payment_required_response(resource_url: str) -> tuple[int, dict]:
    return 402, {
        "x402Version": 1,
        "error": "Payment required",
        "accepts": [payment_requirements(resource_url)],
    }


def http_post_json(url: str, payload: dict, timeout: int = 20) -> dict:
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode())


def http_get_json(url: str, timeout: int = 15) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "AgentPay-Markets/0.1"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode())


def _is_transient_http_error(exc: Exception) -> bool:
    """True for errors worth retrying: 429, 5xx, timeouts, truncated reads."""
    import http.client
    import socket
    if isinstance(exc, urllib.error.HTTPError):
        return exc.code == 429 or exc.code >= 500
    if isinstance(exc, (urllib.error.URLError, socket.timeout, TimeoutError,
                        ConnectionError, http.client.HTTPException,
                        http.client.IncompleteRead)):
        return True
    return False


def rpc_get_transaction(signature: str):
    """
    getTransaction with fallback across public Solana RPCs and retry with
    backoff on transient failures (429 rate-limit, 5xx, timeouts,
    truncated reads). The public mainnet RPC returned HTTP 429 during the
    real mainnet test on 2026-12-12 — a single RPC with no retry made a
    valid payment look unpaid. Returns (tx_dict_or_None, error_or_None):
    tx None + error None means 'transaction not found' on every RPC tried.
    """
    body = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "getTransaction",
        "params": [
            signature,
            {"encoding": "jsonParsed", "maxSupportedTransactionVersion": 0},
        ],
    }
    last_error = None
    for rpc_url in SOLANA_RPCS:
        for attempt in range(3):
            try:
                result = http_post_json(rpc_url, body, timeout=25)
                tx = result.get("result")
                if tx:
                    return tx, None
                # Null result: tx not (yet) visible on this RPC — try the
                # next RPC once instead of failing outright.
                last_error = "transaction not found"
                break
            except Exception as exc:
                last_error = f"solana rpc failed: {exc}"
                if _is_transient_http_error(exc) and attempt < 2:
                    time.sleep(1 * (2 ** attempt))  # 1s, 2s backoff
                    continue
                break  # non-transient, or retries exhausted: next RPC
    return None, last_error


def fetch_live_price(symbol: str) -> dict:
    """Live price from the public CoinGecko API (no key)."""
    coin_id = SYMBOLS[symbol]
    qs = urllib.parse.urlencode(
        {"ids": coin_id, "vs_currencies": "usd", "include_24hr_change": "true"}
    )
    data = http_get_json(f"{COINGECKO}?{qs}")
    entry = data[coin_id]
    return {
        "symbol": symbol,
        "price_usd": entry["usd"],
        "change_24h_pct": round(entry.get("usd_24h_change", 0.0), 2),
        "source": "coingecko",
        "fetched_at": int(time.time()),
    }


# --------------------------------------------------------------------------
# Payment verification
# --------------------------------------------------------------------------

def verify_and_settle_via_facilitator(payment_payload: dict, requirements: dict):
    """
    Primary path: ask the PayAI facilitator to verify, then settle.
    Returns (ok: bool, receipt: dict | None, error: str | None).
    """
    body = {
        "x402Version": 1,
        "paymentPayload": payment_payload,
        "paymentRequirements": requirements,
    }
    verified = None
    for attempt in range(2):
        try:
            verified = http_post_json(f"{FACILITATOR_URL}/verify", body)
            break
        except Exception as exc:
            if _is_transient_http_error(exc) and attempt == 0:
                time.sleep(2)
                continue
            return False, None, f"facilitator verify failed: {exc}"
    if not verified.get("isValid"):
        return False, None, verified.get("invalidReason") or "payment invalid"

    # Idempotency: the same payload must never settle twice.
    payload_key = json.dumps(payment_payload, sort_keys=True)
    if payload_key in SETTLED_PAYLOADS:
        return False, None, "payment already used"
    settled = None
    for attempt in range(2):
        try:
            settled = http_post_json(f"{FACILITATOR_URL}/settle", body)
            break
        except Exception as exc:
            if _is_transient_http_error(exc) and attempt == 0:
                time.sleep(2)
                continue
            return False, None, f"facilitator settle failed: {exc}"
    if not settled.get("success"):
        return False, None, settled.get("errorReason") or "settlement failed"
    SETTLED_PAYLOADS.add(payload_key)
    _save_settled()
    return True, settled, None


def verify_direct_on_chain(signature: str, requirements: dict):
    """
    Fallback path: verify a submitted Solana transaction signature directly
    against the public RPC. The buyer must already have broadcast a USDC
    transfer to PAY_TO. Returns (ok, receipt, error).
    """
    if signature in SETTLED_SIGNATURES:
        return False, None, "signature already used"
    tx, error = rpc_get_transaction(signature)
    if tx is None:
        return False, None, error or "transaction not found"
    meta = tx.get("meta") or {}
    if meta.get("err") is not None:
        return False, None, "transaction failed on-chain"
    # Require a reasonably recent, confirmed transaction.
    block_time = tx.get("blockTime") or 0
    if time.time() - block_time > 600:  # older than 10 minutes: replay risk
        return False, None, "transaction too old"
    # Look for a transferChecked of enough USDC into a token account
    # owned by PAY_TO. The destination is matched precisely: the
    # instruction's destination pubkey -> its index in accountKeys ->
    # the postTokenBalances entry at that index must be owned by PAY_TO.
    required = int(requirements["maxAmountRequired"])
    message = tx.get("transaction", {}).get("message", {}) or {}
    account_keys = message.get("accountKeys") or []
    key_index = {}
    for i, key in enumerate(account_keys):
        key_index[key.get("pubkey") if isinstance(key, dict) else key] = i
    post_balances = {
        bal.get("accountIndex"): bal
        for bal in (meta.get("postTokenBalances") or [])
    }
    found = False
    for ix in message.get("instructions") or []:
        parsed = ix.get("parsed") or {}
        if ix.get("program") != "spl-token" or parsed.get("type") != "transferChecked":
            continue
        info = parsed.get("info") or {}
        if info.get("mint") != USDC_MINT:
            continue
        if int(info.get("tokenAmount", {}).get("amount", "0")) < required:
            continue
        dest_index = key_index.get(info.get("destination"))
        if dest_index is None:
            continue
        bal = post_balances.get(dest_index)
        if bal and bal.get("owner") == PAY_TO and bal.get("mint") == USDC_MINT:
            found = True
            break
    if not found:
        return False, None, "no matching USDC transfer to payTo in transaction"
    SETTLED_SIGNATURES.add(signature)
    _save_settled()
    return True, {"success": True, "transaction": signature, "network": "solana"}, None


# --------------------------------------------------------------------------
# HTTP server
# --------------------------------------------------------------------------

class Handler(BaseHTTPRequestHandler):
    direct_mode = False  # set from --direct

    def log_message(self, *args):  # keep logs quiet
        pass

    def _send(self, status: int, body: dict, extra_headers: dict | None = None):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        for key, value in (extra_headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/health":
            self._send(200, {
                "status": "ok",
                "network": NETWORK,
                "asset": "USDC",
                "payTo": PAY_TO,
                "price_usdc": PRICE_BASE_UNITS / 1_000_000,
                "facilitator": FACILITATOR_URL,
                "mode": "direct" if self.direct_mode else "facilitator",
            })
            return

        if parsed.path != "/v1/crypto/price":
            self._send(404, {"error": "not found"})
            return

        query = urllib.parse.parse_qs(parsed.query)
        symbol = (query.get("symbol") or [""])[0].upper()
        if symbol not in SYMBOLS:
            self._send(400, {
                "error": "unknown symbol",
                "supported": sorted(SYMBOLS),
            })
            return

        host = self.headers.get("Host", "localhost:4021")
        # Stable resource URL: symbol only, never the payment signature.
        resource_url = f"http://{host}{parsed.path}?symbol={symbol}"
        requirements = payment_requirements(resource_url)

        # --- Collect a payment, if one was supplied. ---
        payment_payload = None
        payment_header = self.headers.get("X-PAYMENT")
        if payment_header:
            try:
                payment_payload = json.loads(
                    base64.b64decode(payment_header).decode()
                )
            except Exception:
                payment_payload = None
        if payment_payload is None:
            # Manual-test convenience: ?payment_signature=<tx signature>
            sig_param = (query.get("payment_signature") or [""])[0]
            if sig_param:
                payment_payload = {"scheme": "direct", "signature": sig_param}

        if payment_payload is None:
            status, body = payment_required_response(resource_url)
            self._send(status, body)
            return

        # --- A payment was supplied. Verify it before serving any data. ---
        # Direct payloads ({"scheme": "direct", "signature": ...}) are
        # verified on-chain in any mode; anything else goes to the
        # facilitator, unless the server runs in --direct mode.
        if payment_payload.get("scheme") == "direct" or self.direct_mode:
            signature = payment_payload.get("signature") or ""
            ok, receipt, error = verify_direct_on_chain(signature, requirements)
        else:
            ok, receipt, error = verify_and_settle_via_facilitator(
                payment_payload, requirements
            )

        if not ok:
            status, body = payment_required_response(resource_url)
            body["error"] = f"Payment required ({error})"
            self._send(status, body)
            return

        # --- Paid. Serve the live data. ---
        try:
            price = fetch_live_price(symbol)
        except Exception as exc:
            self._send(502, {"error": f"upstream price feed failed: {exc}"})
            return
        receipt_header = base64.b64encode(
            json.dumps({
                "success": True,
                "transaction": receipt.get("transaction"),
                "network": receipt.get("network", NETWORK),
                "payer": receipt.get("payer"),
            }).encode()
        ).decode()
        price["payment"] = {
            "amount_usdc": PRICE_BASE_UNITS / 1_000_000,
            "settled_tx": receipt.get("transaction"),
            "network": receipt.get("network", NETWORK),
        }
        self._send(200, price, {"X-PAYMENT-RESPONSE": receipt_header})


def main():
    parser = argparse.ArgumentParser(description="AgentPay Markets x402 server (Solana USDC)")
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "4021")))
    parser.add_argument("--host", default=os.environ.get("HOST", "127.0.0.1"))
    parser.add_argument("--direct", action="store_true",
                        help="verify tx signatures directly via Solana RPC instead of the facilitator")
    args = parser.parse_args()
    Handler.direct_mode = args.direct
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"AgentPay Markets x402 server on http://{args.host}:{args.port}")
    print(f"  payTo (Solana USDC): {PAY_TO}")
    print(f"  price per query: ${PRICE_BASE_UNITS / 1_000_000:.3f} USDC")
    print(f"  mode: {'direct on-chain verification' if args.direct else 'facilitator ' + FACILITATOR_URL}")
    print("  WARNING: reference implementation only — not deployed, no TLS,")
    print("  in-memory replay protection only. Do not expose as-is.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
