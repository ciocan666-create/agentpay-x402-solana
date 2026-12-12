#!/usr/bin/env python3
"""
AgentPay Markets — reference x402 payment server (Solana USDC + Base USDC).

Reference implementation only: not deployed, no private keys, no funds moved.
Python 3 standard library only — no pip installs needed.

What it does
------------
* GET /v1/crypto/price?symbol=BTC  -> HTTP 402 with x402 v1 payment terms
  when no X-PAYMENT header is present. The 402 lists TWO rails:
  Solana USDC (payTo = owner's Solana wallet) and Base USDC
  (payTo = owner's Base 0x wallet). Same price: $0.002 per query.
* Same request with a valid X-PAYMENT header -> the payment is verified
  (facilitator verify — no funds move), the live price is fetched, and
  only then is the payment settled through the PayAI x402 facilitator
  (which supports Solana mainnet AND Base mainnet on x402 v1).
  Fetch-before-settle: a buyer must never pay and then get a 502 because
  the price feed failed (that bug cost two real 0.002 USDC payments on
  2026-12-12). Prices are cached briefly (45 s) and CoinGecko falls back
  to Binance so the feed survives a 429.
* The 402 accepts entries carry Bazaar discovery info in the v1
  `outputSchema` field, so a Bazaar-enabled facilitator can catalog the
  endpoint when a payment carrying it settles. Declaring it catalogs
  nothing by itself.
* GET /openapi.json and GET /.well-known/x402 serve machine-readable
  discovery documents (required by x402 catalogs such as x402scan).
* --direct mode: instead of the facilitator, verify a submitted Solana
  transaction signature directly against the public Solana RPC
  (getTransaction, jsonParsed). Fallback / testing path only, Solana only.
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
* Replay protection is persistent: settled signatures and payloads are
  stored in settled.json next to this file (atomic write), so a restart
  cannot re-accept a payment that was already redeemed.
"""

import argparse
import base64
import json
import threading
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
FACILITATOR_URL = "https://facilitator.payai.network"  # settles v1 exact on solana AND base
# Fee payer published by the PayAI facilitator's /supported endpoint
# (checked 2026-12-12). Re-read /supported at deploy time; it can rotate.
FEE_PAYER = "CjNFTjvBhbJJd2B5ePPMHRLx1ELZpa8dwQgGL727eKww"

# --- Base rail (EVM) — added 2026-12-12 ---
BASE_PAY_TO = "0x5101fcdb7f9b13674b582a0ea622652783121873"  # owner's Base (EVM) wallet
BASE_USDC = "0x833589fCD6eDb6E08f4c7C32D4f71b54bd029029"  # USDC on Base (6 decimals)
BASE_NETWORK = "base"  # x402 v1 network id for Base mainnet
# PayAI settles v1 exact on "base" too — checked live 2026-12-12, its
# /supported lists v1 exact on "base" and v2 exact on "eip155:8453", and
# "bazaar" in its extensions. The same facilitator URL serves both rails.
# The Coinbase CDP facilitator (https://x402.org/facilitator) does NOT
# settle Base mainnet — checked live 2026-12-12, its /supported lists
# Base only as base-sepolia (v1) and eip155:84532 (v2). It is NOT used
# for either rail; that gap is documented in SPEC.md §2.

# Bazaar discovery metadata (x402 Bazaar extension, @x402/extensions/bazaar).
# x402 v1 carries discovery info in PaymentRequirements.outputSchema (v2
# uses extensions.bazaar; the SDKs convert between them). Cataloging only
# happens when a paying client echoes the extension and a payment settles
# through a Bazaar-enabled facilitator (PayAI lists "bazaar" in its
# /supported extensions) — declaring it here catalogs nothing by itself.
# serviceName/tags are published in /.well-known/x402 (v1 has no sanctioned
# place for them inside the 402 body itself).
BAZAAR_SERVICE_NAME = "AgentPay Markets"  # <= 32 printable ASCII chars
BAZAAR_TAGS = ["crypto", "stocks", "memecoin", "market-data", "x402"]  # <= 5 tags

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

# Binance spot pairs for the same symbols (fallback when CoinGecko fails).
# api.binance.com geo-blocks US IPs (Render runs in Oregon, US), so
# api.binance.us is tried next — same public endpoints, no key.
BINANCE_SYMBOLS = {
    "BTC": "BTCUSDT",
    "ETH": "ETHUSDT",
    "SOL": "SOLUSDT",
    "DOGE": "DOGEUSDT",
    "XRP": "XRPUSDT",
    "ADA": "ADAUSDT",
}
BINANCE_HOSTS = ["https://api.binance.com", "https://api.binance.us"]

# Short in-memory price cache: repeated queries inside the TTL reuse the
# last fetched price instead of hammering the free feeds. CoinGecko
# rate-limits aggressively — HTTP 429 caused two real paid queries to
# fail with 502 on 2026-12-12. The handler always returns a copy of the
# cached dict, so it can add the payment block without polluting it.
PRICE_CACHE_TTL = 45  # seconds
_PRICE_CACHE: dict = {}
_PRICE_CACHE_LOCK = threading.Lock()

# Settled payments seen by this process (replay protection).
# Persisted to settled.json next to this file so a restart cannot
# re-accept a payment that was already redeemed. The file holds only
# public transaction signatures and payload hashes — no secrets.
SETTLED_SIGNATURES = set()
SETTLED_PAYLOADS = set()

# Serializes the whole paid-request flow (verify -> fetch price ->
# settle/record) so two concurrent requests can never settle or record
# the same payment twice.
_PAYMENT_LOCK = threading.Lock()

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

def bazaar_output_schema(symbol: str) -> dict:
    """Discovery info for the Bazaar extension, in the x402 v1 format.

    v1 carries Bazaar discovery data in PaymentRequirements.outputSchema
    (v2 puts it in extensions.bazaar; the SDKs convert between them).
    The client echoes this into the payment payload; a Bazaar-enabled
    facilitator catalogs the resource when a payment carrying it settles.
    The example price below is the real mainnet test result of
    2026-12-12 (BTC 47,658 $) — an example, not a live quote.
    """
    return {
        "input": {
            "type": "http",
            "method": "GET",
            "queryParams": {"symbol": symbol},
        },
        "output": {
            "type": "json",
            "schema": {
                "type": "object",
                "properties": {
                    "symbol": {"type": "string"},
                    "price_usd": {"type": "number"},
                    "change_24h_pct": {"type": "number"},
                    "source": {"type": "string", "enum": ["coingecko", "binance"]},
                    "fetched_at": {"type": "integer"},
                    "payment": {
                        "type": "object",
                        "properties": {
                            "amount_usdc": {"type": "number"},
                            "settled_tx": {"type": "string"},
                            "network": {"type": "string"},
                        },
                    },
                },
            },
            "example": {
                "symbol": symbol,
                "price_usd": 47658,
                "change_24h_pct": 1.87,
                "source": "coingecko",
                "fetched_at": 1797073754,
                "payment": {
                    "amount_usdc": 0.002,
                    "settled_tx": "<transaction signature>",
                    "network": "solana",
                },
            },
        },
    }


def _symbol_from_resource(resource_url: str) -> str:
    try:
        return (urllib.parse.parse_qs(urllib.parse.urlparse(resource_url).query)
                .get("symbol") or ["BTC"])[0].upper()
    except Exception:
        return "BTC"


def payment_requirements_solana(resource_url: str) -> dict:
    """The x402 v1 'accepts' entry for this endpoint (Solana USDC)."""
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
        "outputSchema": bazaar_output_schema(_symbol_from_resource(resource_url)),
    }


def payment_requirements_base(resource_url: str) -> dict:
    """The x402 v1 'accepts' entry for this endpoint (USDC on Base).

    EVM v1 exact: the buyer signs an EIP-3009 transferWithAuthorization
    of PRICE_BASE_UNITS of Base USDC to BASE_PAY_TO; the facilitator
    verifies and settles it. Settled by PayAI, which lists v1 exact on
    "base" in its live /supported (checked 2026-12-12). The Coinbase CDP
    facilitator does NOT settle Base mainnet (base-sepolia only), so it
    is not used for this rail. extra.name is exactly "USD Coin": PayAPI
    Market requires that string on Base USDC.
    """
    return {
        "scheme": "exact",
        "network": BASE_NETWORK,
        "maxAmountRequired": str(PRICE_BASE_UNITS),
        "resource": resource_url,
        "description": "Live crypto price in USD — AgentPay Markets",
        "mimeType": "application/json",
        "payTo": BASE_PAY_TO,
        "maxTimeoutSeconds": 60,
        "asset": BASE_USDC,
        "extra": {
            "name": "USD Coin",
            "version": "2",
        },
        "outputSchema": bazaar_output_schema(_symbol_from_resource(resource_url)),
    }


def payment_requirements(resource_url: str) -> dict:
    """Backwards-compatible alias: the Solana accepts entry."""
    return payment_requirements_solana(resource_url)


def payment_requirements_all(resource_url: str) -> list:
    """Both rails, in the order offered to buyers: Solana first, Base second."""
    return [
        payment_requirements_solana(resource_url),
        payment_requirements_base(resource_url),
    ]


def payment_required_response(resource_url: str) -> tuple[int, dict]:
    return 402, {
        "x402Version": 1,
        "error": "Payment required",
        "accepts": payment_requirements_all(resource_url),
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


def _fetch_coingecko_price(symbol: str) -> dict:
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


def _fetch_binance_price(symbol: str, host: str) -> dict:
    """Live price from a Binance public 24h ticker (no key)."""
    pair = BINANCE_SYMBOLS[symbol]
    data = http_get_json(f"{host}/api/v3/ticker/24hr?symbol={pair}")
    return {
        "symbol": symbol,
        "price_usd": float(data["lastPrice"]),
        "change_24h_pct": round(float(data["priceChangePercent"]), 2),
        "source": "binance",
        "fetched_at": int(time.time()),
    }


def fetch_live_price(symbol: str) -> dict:
    """Live price, cheapest path first: fresh cache, CoinGecko, Binance.

    Raises the last feed error if every source fails. The caller must
    treat that as 'do not settle' — never as 'settle then 502'.
    Always returns a copy, so the caller can add its payment block
    without polluting the cache.
    """
    now = time.time()
    with _PRICE_CACHE_LOCK:
        cached, cached_at = _PRICE_CACHE.get(symbol, (None, 0))
        if cached is not None and now - cached_at < PRICE_CACHE_TTL:
            return dict(cached)
    last_error = None
    sources = [lambda: _fetch_coingecko_price(symbol)]
    sources += [lambda h=h: _fetch_binance_price(symbol, h)
                for h in BINANCE_HOSTS]
    for fetch in sources:
        try:
            result = fetch()
        except Exception as exc:  # 429 / 5xx / timeout / bad payload: next source
            last_error = exc
            continue
        with _PRICE_CACHE_LOCK:
            _PRICE_CACHE[symbol] = (result, time.time())
        return dict(result)
    raise RuntimeError(f"all price sources failed: {last_error}")


# --------------------------------------------------------------------------
# Payment verification
# --------------------------------------------------------------------------

def _payload_key(payment_payload: dict) -> str:
    return json.dumps(payment_payload, sort_keys=True)


def verify_via_facilitator(payment_payload: dict, requirements: dict):
    """Verify only: ask the PayAI facilitator to check the signed payload.

    No funds move here. Returns (ok: bool, error: str | None). The
    payload is settled separately, after the price has been fetched.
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
            return False, f"facilitator verify failed: {exc}"
    if not verified.get("isValid"):
        return False, verified.get("invalidReason") or "payment invalid"

    # Idempotency: the same payload must never settle twice.
    if _payload_key(payment_payload) in SETTLED_PAYLOADS:
        return False, "payment already used"
    return True, None


def settle_via_facilitator(payment_payload: dict, requirements: dict):
    """Settle a previously verified payload. Returns (ok, receipt, error).

    Call only after the price is in hand — this is the step that moves
    the buyer's money, so it must be the last thing before serving data.
    """
    body = {
        "x402Version": 1,
        "paymentPayload": payment_payload,
        "paymentRequirements": requirements,
    }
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
    SETTLED_PAYLOADS.add(_payload_key(payment_payload))
    _save_settled()
    return True, settled, None


def verify_direct_on_chain(signature: str, requirements: dict):
    """
    Check a submitted Solana transaction signature directly against the
    public RPC. The buyer must already have broadcast a USDC transfer
    to PAY_TO. Returns (ok: bool, error: str | None).

    This only CHECKS — it does not record the signature. The caller
    records it (record_direct_settlement) only after the price has been
    fetched, so a feed failure can never leave a buyer paid and dataless.
    """
    if signature in SETTLED_SIGNATURES:
        return False, "signature already used"
    tx, error = rpc_get_transaction(signature)
    if tx is None:
        return False, error or "transaction not found"
    meta = tx.get("meta") or {}
    if meta.get("err") is not None:
        return False, "transaction failed on-chain"
    # Require a reasonably recent, confirmed transaction.
    block_time = tx.get("blockTime") or 0
    if time.time() - block_time > 600:  # older than 10 minutes: replay risk
        return False, "transaction too old"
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
        return False, "no matching USDC transfer to payTo in transaction"
    return True, None


def record_direct_settlement(signature: str) -> bool:
    """Record a verified direct payment as used, after the price is in
    hand. Must be called while holding _PAYMENT_LOCK. Returns False if
    the signature was already recorded (a concurrent duplicate) — the
    caller must then refuse to serve data for it."""
    if signature in SETTLED_SIGNATURES:
        return False
    SETTLED_SIGNATURES.add(signature)
    _save_settled()
    return True


def openapi_document(host: str) -> dict:
    """OpenAPI 3.0 description of exactly what this server serves.

    Only real endpoints are listed — nothing is invented. The servers URL
    is built from the request Host, so the document is accurate on any
    origin (local test port, tunnel, Render).
    """
    base = f"https://{host}"
    return {
        "openapi": "3.0.3",
        "info": {
            "title": "AgentPay Markets — x402 live market data",
            "version": "0.2.0",
            "description": (
                "Live crypto prices in USD, paid per query in USDC via "
                "x402 v1 — two rails: Solana (payTo = owner's Solana "
                "wallet) and Base (payTo = owner's Base 0x wallet). "
                "GET /v1/crypto/price without payment returns HTTP 402 "
                "with the payment terms for both rails; repeat the request "
                "with an X-PAYMENT header carrying the signed payment to "
                "receive the price. Price: $0.002 USDC per query, either rail."
            ),
        },
        "servers": [{"url": base}],
        "paths": {
            "/v1/crypto/price": {
                "get": {
                    "summary": "Live crypto price in USD (x402 paid)",
                    "parameters": [
                        {
                            "name": "symbol",
                            "in": "query",
                            "required": True,
                            "schema": {"type": "string", "enum": sorted(SYMBOLS)},
                        },
                        {
                            "name": "payment_signature",
                            "in": "query",
                            "required": False,
                            "description": (
                                "Manual-test convenience: a Solana transaction "
                                "signature of a USDC transfer to payTo, "
                                "verified on-chain instead of an X-PAYMENT header."
                            ),
                            "schema": {"type": "string"},
                        },
                    ],
                    "responses": {
                        "200": {
                            "description": "Live price JSON for a paid query.",
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "#/components/schemas/PriceResponse"}
                                }
                            },
                        },
                        "400": {"description": "Unknown symbol — no price is invented."},
                        "402": {
                            "description": "Payment required — x402 v1 accepts entries (Solana USDC and Base USDC).",
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "#/components/schemas/PaymentRequired"}
                                }
                            },
                        },
                        "503": {
                            "description": "Price feed unavailable — payment not taken, retry later.",
                        },
                    },
                }
            },
            "/health": {
                "get": {
                    "summary": "Service health and payment terms summary",
                    "responses": {"200": {"description": "Server is up."}},
                }
            },
            "/openapi.json": {
                "get": {
                    "summary": "This OpenAPI document",
                    "responses": {"200": {"description": "OpenAPI 3.0 JSON."}},
                }
            },
            "/.well-known/x402": {
                "get": {
                    "summary": "x402 discovery document",
                    "responses": {"200": {"description": "x402 discovery JSON."}},
                }
            },
        },
        "components": {
            "schemas": {
                "PriceResponse": {
                    "type": "object",
                    "properties": {
                        "symbol": {"type": "string"},
                        "price_usd": {"type": "number"},
                        "change_24h_pct": {"type": "number"},
                        "source": {"type": "string", "enum": ["coingecko", "binance"]},
                        "fetched_at": {"type": "integer"},
                        "payment": {
                            "type": "object",
                            "properties": {
                                "amount_usdc": {"type": "number"},
                                "settled_tx": {"type": "string"},
                                "network": {"type": "string"},
                            },
                        },
                    },
                },
                "PaymentRequired": {
                    "type": "object",
                    "properties": {
                        "x402Version": {"type": "integer", "example": 1},
                        "error": {"type": "string"},
                        "accepts": {
                            "type": "array",
                            "items": {"$ref": "#/components/schemas/PaymentRequirements"},
                        },
                    },
                },
                "PaymentRequirements": {
                    "type": "object",
                    "properties": {
                        "scheme": {"type": "string", "example": "exact"},
                        "network": {"type": "string", "example": "solana"},
                        "maxAmountRequired": {"type": "string", "example": "2000"},
                        "resource": {"type": "string"},
                        "description": {"type": "string"},
                        "mimeType": {"type": "string"},
                        "payTo": {"type": "string"},
                        "maxTimeoutSeconds": {"type": "integer", "example": 60},
                        "asset": {"type": "string"},
                        "extra": {"type": "object"},
                    },
                },
            }
        },
    }


def x402_discovery_document(host: str) -> dict:
    """Machine-readable x402 discovery document (what x402scan looks for).

    Lists the one paid resource this origin serves, with the exact
    payment terms from the live 402 response — built by the same
    payment_requirements_all() helper, so it cannot drift from the 402.
    Both rails are listed. The "service" and "extensions.bazaar" blocks
    publish the Bazaar discovery metadata: the endpoint is discoverable,
    but cataloging only happens when a payment carrying the extension
    settles through a Bazaar-enabled facilitator (PayAI lists "bazaar"
    in its /supported extensions).
    """
    resource_url = f"https://{host}/v1/crypto/price?symbol=BTC"
    accepts = payment_requirements_all(resource_url)
    return {
        "x402Version": 1,
        "name": "AgentPay Markets",
        "description": (
            "Live crypto prices in USD, paid per query in USDC via x402 v1 — "
            "two rails: Solana and Base."
        ),
        "resource": resource_url,
        "accepts": accepts,
        "accepted": accepts,
        "networks": [NETWORK, BASE_NETWORK],
        "rails": [
            {
                "network": NETWORK,
                "scheme": "exact",
                "asset": USDC_MINT,
                "payTo": PAY_TO,
                "price_usdc": PRICE_BASE_UNITS / 1_000_000,
                "facilitator": FACILITATOR_URL,
            },
            {
                "network": BASE_NETWORK,
                "scheme": "exact",
                "asset": BASE_USDC,
                "payTo": BASE_PAY_TO,
                "price_usdc": PRICE_BASE_UNITS / 1_000_000,
                "facilitator": FACILITATOR_URL,
            },
        ],
        "scheme": "exact",
        "asset": USDC_MINT,
        "payTo": PAY_TO,
        "price_usdc": PRICE_BASE_UNITS / 1_000_000,
        "maxAmountRequired": str(PRICE_BASE_UNITS),
        "service": {
            "name": BAZAAR_SERVICE_NAME,
            "tags": BAZAAR_TAGS,
        },
        "extensions": {
            "bazaar": {
                "discoverable": True,
                "info": bazaar_output_schema("BTC"),
            }
        },
        "endpoints": [
            {
                "method": "GET",
                "resource": resource_url,
                "description": "Live crypto price in USD — AgentPay Markets",
                "price_usdc": PRICE_BASE_UNITS / 1_000_000,
                "accepts": accepts,
            }
        ],
        "documentation": f"https://{host}/openapi.json",
    }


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
        host = self.headers.get("Host", "localhost:4021")
        if parsed.path == "/health":
            self._send(200, {
                "status": "ok",
                "network": NETWORK,
                "asset": "USDC",
                "payTo": PAY_TO,
                "price_usdc": PRICE_BASE_UNITS / 1_000_000,
                "facilitator": FACILITATOR_URL,
                "mode": "direct" if self.direct_mode else "facilitator",
                "networks": [NETWORK, BASE_NETWORK],
                "base": {
                    "network": BASE_NETWORK,
                    "asset": "USDC",
                    "assetAddress": BASE_USDC,
                    "payTo": BASE_PAY_TO,
                    "facilitator": FACILITATOR_URL,
                },
            })
            return

        if parsed.path == "/openapi.json":
            self._send(200, openapi_document(host))
            return

        if parsed.path == "/.well-known/x402":
            self._send(200, x402_discovery_document(host))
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

        # Stable resource URL: symbol only, never the payment signature.
        resource_url = f"http://{host}{parsed.path}?symbol={symbol}"
        all_requirements = payment_requirements_all(resource_url)
        # The Solana entry, used for direct (Solana-only) verification.
        # Facilitator payments use the entry matching the payload's network
        # ("solana" or "base") — picked below, at verify/settle time.
        requirements = all_requirements[0]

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

        # --- A payment was supplied. Order matters (2026-12-12 bug fix):
        # verify first (no funds move), then fetch the price, and only
        # then settle/record the payment. A buyer must never pay and get
        # a 502 because the price feed failed. The whole paid flow runs
        # under one lock so a payment cannot be settled twice by two
        # concurrent requests.
        with _PAYMENT_LOCK:
            # Direct payloads ({"scheme": "direct", "signature": ...}) are
            # verified on-chain in any mode; anything else goes to the
            # facilitator, unless the server runs in --direct mode.
            # Direct verification is Solana-only: there is no direct
            # on-chain path for Base (its payments go through the
            # facilitator, which settles v1 exact on "base").
            active_requirements = requirements
            if payment_payload.get("scheme") == "direct" or self.direct_mode:
                signature = payment_payload.get("signature") or ""
                ok, error = verify_direct_on_chain(signature, requirements)
                if not ok:
                    status, body = payment_required_response(resource_url)
                    body["error"] = f"Payment required ({error})"
                    self._send(status, body)
                    return
                is_direct = True
            else:
                # Route the payment to the rail its payload names.
                # The v1 payload carries "network": "solana" or "base".
                network = str(payment_payload.get("network") or "").lower()
                matched = next(
                    (r for r in all_requirements if r["network"] == network),
                    None,
                )
                if matched is None:
                    status, body = payment_required_response(resource_url)
                    body["error"] = "Payment required (unsupported payment network)"
                    self._send(status, body)
                    return
                active_requirements = matched
                ok, error = verify_via_facilitator(payment_payload, matched)
                if not ok:
                    status, body = payment_required_response(resource_url)
                    body["error"] = f"Payment required ({error})"
                    self._send(status, body)
                    return
                is_direct = False

            # --- Price BEFORE settle. If the feed is down, the payment
            # is not taken: 503, and the buyer can retry.
            try:
                price = fetch_live_price(symbol)
            except Exception as exc:
                self._send(503, {
                    "error": "price feed unavailable — payment not taken, please retry",
                    "detail": str(exc),
                })
                return

            # --- Settle / record, only now that the data is in hand. ---
            if is_direct:
                if not record_direct_settlement(signature):
                    status, body = payment_required_response(resource_url)
                    body["error"] = "Payment required (signature already used)"
                    self._send(status, body)
                    return
                receipt = {"success": True, "transaction": signature,
                           "network": NETWORK}
            else:
                ok, receipt, error = settle_via_facilitator(
                    payment_payload, active_requirements
                )
                if not ok:
                    status, body = payment_required_response(resource_url)
                    body["error"] = f"Payment required ({error})"
                    self._send(status, body)
                    return

        # --- Paid and settled. Serve the live data. ---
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
    parser = argparse.ArgumentParser(description="AgentPay Markets x402 server (Solana USDC + Base USDC)")
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "4021")))
    parser.add_argument("--host", default=os.environ.get("HOST", "127.0.0.1"))
    parser.add_argument("--direct", action="store_true",
                        help="verify Solana tx signatures directly via Solana RPC instead of the facilitator (Solana rail only)")
    args = parser.parse_args()
    Handler.direct_mode = args.direct
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"AgentPay Markets x402 server on http://{args.host}:{args.port}")
    print(f"  payTo (Solana USDC): {PAY_TO}")
    print(f"  payTo (Base USDC): {BASE_PAY_TO}")
    print(f"  price per query: ${PRICE_BASE_UNITS / 1_000_000:.3f} USDC (either rail)")
    print(f"  mode: {'direct on-chain verification (Solana only)' if args.direct else 'facilitator ' + FACILITATOR_URL}")
    print("  WARNING: reference implementation only — not deployed, no TLS.")
    print("  Replay protection is persisted in settled.json next to this file.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
