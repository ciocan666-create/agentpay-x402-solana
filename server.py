#!/usr/bin/env python3
"""
AgentPay Markets — reference x402 payment server (Solana USDC + Base USDC).

Reference implementation only: not deployed, no private keys, no funds moved.
Python 3 standard library only — no pip installs needed.

What it does
------------
* GET /v1/crypto/price?symbol=BTC  -> HTTP 402 with x402 payment terms
  when no payment header is present. The 402 is DUAL-STACK (v1 + v2,
  added 2026-12-12 because x402scan requires v2):
  - Body: x402 v1 JSON, {"x402Version": 1, "accepts": [...]} — the two
    v1 rails (Solana USDC, Base USDC) the proven v1 flow uses.
  - PAYMENT-REQUIRED header: base64 x402 v2 PaymentRequired object,
    {"x402Version": 2, "resource": {...}, "accepts": [...]} — the same
    two rails in v2 form (CAIP-2 networks, "amount" instead of
    "maxAmountRequired", input/output schemas).
* Three more paid endpoints, same price (0.002 USDC), same 402 shape,
  same verify -> fetch -> settle order (added 2026-12-12, TRACK A):
  GET /v1/stocks/price?symbol=AAPL (live US stock price, Yahoo Finance
  chart API — Stooq times out from this VM, see fetch_live_stock),
  GET /v1/memecoin/top (top memecoin by 24h volume, CoinGecko
  coins/markets category meme-token), GET /v1/market/fear-greed
  (Crypto Fear & Greed index, api.alternative.me). All three are
  listed in /openapi.json and /.well-known/x402.
  v2 payments arrive in the PAYMENT-SIGNATURE header and are verified /
  settled through the PayAI facilitator's v2 calls (PayAI lists v2
  exact on solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp AND eip155:8453 —
  checked live 2026-12-12). The Coinbase CDP facilitator settles NO
  mainnet rail on v1 or v2 (Base only base-sepolia / eip155:84532,
  Solana only solana-devnet / solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1),
  so it is not used for either rail.
* Same request with a valid payment header -> the payment is verified
  (facilitator verify — no funds move), the live price is fetched, and
  only then is the payment settled through the PayAI x402 facilitator.
  Fetch-before-settle: a buyer must never pay and then get a 502 because
  the price feed failed (that bug cost two real 0.002 USDC payments on
  2026-12-12). Prices are cached briefly (45 s) and CoinGecko falls back
  to Binance so the feed survives a 429. The 200 response carries BOTH
  settlement headers: X-PAYMENT-RESPONSE (v1) and PAYMENT-RESPONSE (v2).
* GET /openapi.json and GET /.well-known/x402 serve machine-readable
  discovery documents (required by x402 catalogs such as x402scan);
  both now describe v1 and v2.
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
BASE_USDC = "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913"  # USDC on Base (6 decimals)
BASE_NETWORK = "base"  # x402 v1 network id for Base mainnet
# PayAI settles v1 exact on "base" too — checked live 2026-12-12, its
# /supported lists v1 exact on "base" and v2 exact on "eip155:8453", and
# "bazaar" in its extensions. The same facilitator URL serves both rails.
# The Coinbase CDP facilitator (https://x402.org/facilitator) does NOT
# settle Base mainnet — checked live 2026-12-12, its /supported lists
# Base only as base-sepolia (v1) and eip155:84532 (v2). It is NOT used
# for either rail; that gap is documented in SPEC.md §2.

# --- x402 v2 (CAIP-2 network ids) — added 2026-12-12 ---
# x402scan requires v2 ("x402 v1 response detected — migrate to v2
# spec"). v2 uses CAIP-2 network ids and "amount" instead of
# "maxAmountRequired"; the rest of the terms are identical to v1.
SOLANA_NETWORK_V2 = "solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp"  # Solana mainnet
BASE_NETWORK_V2 = "eip155:8453"  # Base mainnet (chain id 8453)
# PayAI settles v2 exact on BOTH mainnet rails — checked live
# 2026-12-12, its /supported lists v2 exact on
# "solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp" (fee payer CjNFTjvB...)
# and "eip155:8453", and "bazaar" in its extensions. The Coinbase CDP
# facilitator settles NO mainnet rail on v2 either (Base only
# eip155:84532, Solana only solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1,
# both testnets), so it is not used. Consensus is a v2-only backup
# (solana mainnet v2, fee payer J6EHzeiW...); see SPEC.md §2.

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

# --- Stocks (added 2026-12-12, TRACK A) ---
# US stock symbols served by /v1/stocks/price. Unknown symbols get a 400 —
# never an invented price.
STOCK_SYMBOLS = {"SPY", "QQQ", "AAPL", "NVDA", "TSLA", "MSFT", "AMZN", "META"}
# Source: Yahoo Finance chart API (public, no key) — verified live from
# this VM 2026-12-12 (AAPL 338.65 $, regularMarketPrice +
# chartPreviousClose + currentTradingPeriod). Stooq CSV
# (https://stooq.com/q/l/?s=aapl.us&f=sd2t2ohlcv&h&e=csv) was tried
# first and TIMES OUT from this VM (curl exit 28, twice, 10-15 s) — it
# is NOT used; do not re-add it without re-verifying it responds.
# query1 and query2 are the same API on two hosts (fallback if one fails).
YAHOO_HOSTS = ["https://query1.finance.yahoo.com", "https://query2.finance.yahoo.com"]

# --- Memecoin + Fear & Greed (added 2026-12-12, TRACK A) ---
# Top memecoin: CoinGecko coins/markets, category meme-token, sorted by
# 24h volume — verified live 2026-12-12 (DOGE top, volume ~313M $).
COINGECKO_MARKETS = "https://api.coingecko.com/api/v3/coins/markets"
# Fear & Greed: api.alternative.me/fng — verified live 2026-12-12
# (value 7, "Extreme Fear").
FEAR_GREED_URL = "https://api.alternative.me/fng/?limit=1"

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

def _endpoint_from_resource(resource_url: str) -> str:
    """Which paid endpoint a resource URL names: crypto | stocks |
    memecoin | fear-greed. Drives the 402 description and schemas."""
    path = urllib.parse.urlparse(resource_url).path
    if path.startswith("/v1/stocks/price"):
        return "stocks"
    if path.startswith("/v1/memecoin/top"):
        return "memecoin"
    if path.startswith("/v1/market/fear-greed"):
        return "fear-greed"
    return "crypto"


ENDPOINT_DESCRIPTIONS = {
    "crypto": "Live crypto price in USD — AgentPay Markets",
    "stocks": "Live US stock price in USD — AgentPay Markets",
    "memecoin": "Top memecoin by 24h volume — AgentPay Markets",
    "fear-greed": "Crypto Fear & Greed index — AgentPay Markets",
}


def bazaar_output_schema(symbol: str, endpoint: str = "crypto") -> dict:
    """Discovery info for the Bazaar extension, in the x402 v1 format.

    v1 carries Bazaar discovery data in PaymentRequirements.outputSchema
    (v2 puts it in extensions.bazaar; the SDKs convert between them).
    The client echoes this into the payment payload; a Bazaar-enabled
    facilitator catalogs the resource when a payment carrying it settles.
    Examples below are real values observed live 2026-12-12 — examples,
    not live quotes. The crypto example price (BTC 47,658 $) is the real
    mainnet test result of 2026-12-12.
    """
    if endpoint == "stocks":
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
                        "market_open": {"type": "boolean"},
                        "as_of": {"type": "integer"},
                        "source": {"type": "string", "enum": ["yahoo"]},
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
                    "price_usd": 338.65,
                    "change_24h_pct": -0.81,
                    "market_open": False,
                    "as_of": 1797022801,
                    "source": "yahoo",
                    "fetched_at": 1797033600,
                    "payment": {
                        "amount_usdc": 0.002,
                        "settled_tx": "<transaction signature>",
                        "network": "solana",
                    },
                },
            },
        }
    if endpoint == "memecoin":
        return {
            "input": {"type": "http", "method": "GET", "queryParams": {}},
            "output": {
                "type": "json",
                "schema": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string"},
                        "symbol": {"type": "string"},
                        "price_usd": {"type": "number"},
                        "change_24h_pct": {"type": "number"},
                        "volume_24h_usd": {"type": "number"},
                        "source": {"type": "string", "enum": ["coingecko"]},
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
                    "name": "Dogecoin",
                    "symbol": "DOGE",
                    "price_usd": 0.04766983,
                    "change_24h_pct": 0.95,
                    "volume_24h_usd": 313112645,
                    "source": "coingecko",
                    "fetched_at": 1797033600,
                    "payment": {
                        "amount_usdc": 0.002,
                        "settled_tx": "<transaction signature>",
                        "network": "solana",
                    },
                },
            },
        }
    if endpoint == "fear-greed":
        return {
            "input": {"type": "http", "method": "GET", "queryParams": {}},
            "output": {
                "type": "json",
                "schema": {
                    "type": "object",
                    "properties": {
                        "value": {"type": "integer"},
                        "label": {"type": "string"},
                        "timestamp": {"type": "integer"},
                        "source": {"type": "string", "enum": ["alternative.me"]},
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
                    "value": 7,
                    "label": "Extreme Fear",
                    "timestamp": 1797033600,
                    "source": "alternative.me",
                    "fetched_at": 1797033600,
                    "payment": {
                        "amount_usdc": 0.002,
                        "settled_tx": "<transaction signature>",
                        "network": "solana",
                    },
                },
            },
        }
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
    endpoint = _endpoint_from_resource(resource_url)
    return {
        "scheme": "exact",
        "network": NETWORK,
        "maxAmountRequired": str(PRICE_BASE_UNITS),
        "resource": resource_url,
        "description": ENDPOINT_DESCRIPTIONS[endpoint],
        "mimeType": "application/json",
        "payTo": PAY_TO,
        "maxTimeoutSeconds": 60,
        "asset": USDC_MINT,
        "extra": {
            "name": "USDC",
            "version": "2",
            "feePayer": FEE_PAYER,
        },
        "outputSchema": bazaar_output_schema(_symbol_from_resource(resource_url), endpoint),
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
    endpoint = _endpoint_from_resource(resource_url)
    return {
        "scheme": "exact",
        "network": BASE_NETWORK,
        "maxAmountRequired": str(PRICE_BASE_UNITS),
        "resource": resource_url,
        "description": ENDPOINT_DESCRIPTIONS[endpoint],
        "mimeType": "application/json",
        "payTo": BASE_PAY_TO,
        "maxTimeoutSeconds": 60,
        "asset": BASE_USDC,
        "extra": {
            "name": "USD Coin",
            "version": "2",
        },
        "outputSchema": bazaar_output_schema(_symbol_from_resource(resource_url), endpoint),
    }


def payment_requirements(resource_url: str) -> dict:
    """Backwards-compatible alias: the Solana accepts entry."""
    return payment_requirements_solana(resource_url)


def payment_requirements_all(resource_url: str) -> list:
    """Both rails, in the order offered to buyers: Base first, Solana second.

    Base MUST be first: PayAPI Market's probe rejects the listing with
    code "solana_first" if the Base accept is not accepts[0]
    ("Base is in this challenge, but it is not first"). The order is
    presentation only — payment routing picks the entry matching
    paymentPayload.network, so the Solana flow is unaffected.
    """
    return [
        payment_requirements_base(resource_url),
        payment_requirements_solana(resource_url),
    ]


def payment_required_response(resource_url: str) -> tuple[int, dict]:
    return 402, {
        "x402Version": 1,
        "error": "Payment required",
        "accepts": payment_requirements_all(resource_url),
    }


# --------------------------------------------------------------------------
# x402 v2 — same two rails, CAIP-2 networks, "amount", input/output schemas
# --------------------------------------------------------------------------

def payment_requirements_v2_solana(resource_url: str) -> dict:
    """The x402 v2 'accepts' entry for this endpoint (Solana USDC).

    v2 differences from the v1 entry: network is the CAIP-2 id
    "solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp", the price field is
    "amount" (not "maxAmountRequired"), and resource/description live
    in the top-level PaymentRequired.resource object, not in each
    entry. The outputSchema (input + output) is what x402scan's
    SCHEMA_INPUT_MISSING / SCHEMA_OUTPUT_MISSING warnings asked for.
    """
    endpoint = _endpoint_from_resource(resource_url)
    return {
        "scheme": "exact",
        "network": SOLANA_NETWORK_V2,
        "amount": str(PRICE_BASE_UNITS),
        "asset": USDC_MINT,
        "payTo": PAY_TO,
        "maxTimeoutSeconds": 60,
        "extra": {
            "name": "USDC",
            "version": "2",
            "feePayer": FEE_PAYER,
        },
        "outputSchema": bazaar_output_schema(_symbol_from_resource(resource_url), endpoint),
    }


def payment_requirements_v2_base(resource_url: str) -> dict:
    """The x402 v2 'accepts' entry for this endpoint (USDC on Base)."""
    endpoint = _endpoint_from_resource(resource_url)
    return {
        "scheme": "exact",
        "network": BASE_NETWORK_V2,
        "amount": str(PRICE_BASE_UNITS),
        "asset": BASE_USDC,
        "payTo": BASE_PAY_TO,
        "maxTimeoutSeconds": 60,
        "extra": {
            "name": "USD Coin",
            "version": "2",
        },
        "outputSchema": bazaar_output_schema(_symbol_from_resource(resource_url), endpoint),
    }


def payment_requirements_v2_all(resource_url: str) -> list:
    """Both rails in v2 form: Base first, Solana second (same order as v1,
    so PayAPI-style probes that read the v2 header see Base first too)."""
    return [
        payment_requirements_v2_base(resource_url),
        payment_requirements_v2_solana(resource_url),
    ]


def payment_required_v2(resource_url: str, error: str | None = None) -> dict:
    """The x402 v2 PaymentRequired object, sent base64 in the
    PAYMENT-REQUIRED response header (the canonical v2 transport).

    Resource metadata lives in the top-level "resource" object
    (ResourceInfo: url, description, mimeType, serviceName, tags);
    the Bazaar extension is declared at top level, per
    @x402/extensions/bazaar (v2 uses extensions.bazaar; v1 used
    outputSchema). Declaring it catalogs nothing by itself — see
    the Bazaar note in the module docstring.
    """
    symbol = _symbol_from_resource(resource_url)
    endpoint = _endpoint_from_resource(resource_url)
    body = {
        "x402Version": 2,
        "resource": {
            "url": resource_url,
            "description": ENDPOINT_DESCRIPTIONS[endpoint],
            "mimeType": "application/json",
            "serviceName": BAZAAR_SERVICE_NAME,
            "tags": BAZAAR_TAGS,
        },
        "accepts": payment_requirements_v2_all(resource_url),
        "extensions": {
            "bazaar": {
                "discoverable": True,
                "info": bazaar_output_schema(symbol, endpoint),
            }
        },
    }
    if error:
        body["error"] = f"Payment required ({error})"
    return body


def payment_required_headers(resource_url: str, error: str | None = None) -> dict:
    """The v2 transport header for a 402: base64 PaymentRequired."""
    encoded = base64.b64encode(
        json.dumps(payment_required_v2(resource_url, error)).encode()
    ).decode()
    return {"PAYMENT-REQUIRED": encoded}


def _b64_json(obj: dict) -> str:
    return base64.b64encode(json.dumps(obj).encode()).decode()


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


def _cached_fetch(cache_key: str, fetch_fn):
    """Shared 45 s cache for the non-crypto endpoints (separate cache
    key per endpoint, same TTL as the crypto price cache). Returns a
    copy, so the caller can add its payment block without polluting
    the cache. Raises the feed error if the fetch fails."""
    now = time.time()
    with _PRICE_CACHE_LOCK:
        cached, cached_at = _PRICE_CACHE.get(cache_key, (None, 0))
        if cached is not None and now - cached_at < PRICE_CACHE_TTL:
            return dict(cached)
    result = fetch_fn()
    with _PRICE_CACHE_LOCK:
        _PRICE_CACHE[cache_key] = (result, time.time())
    return dict(result)


def _fetch_yahoo_stock(symbol: str, host: str) -> dict:
    """Live US stock price from the Yahoo Finance chart API (no key).

    Uses meta.regularMarketPrice (last trade / last close) and
    meta.chartPreviousClose for the 24h change, and
    meta.currentTradingPeriod.regular (start/end, US Eastern) to say
    whether the market is open right now. Outside market hours the
    price returned IS the last close and market_open is False — the
    response says so; a price is never invented.
    """
    data = http_get_json(
        f"{host}/v8/finance/chart/{symbol}?range=5d&interval=1d")
    result = (data.get("chart") or {}).get("result") or []
    if not result:
        raise RuntimeError(f"yahoo: no chart result for {symbol}: {data}")
    meta = result[0].get("meta") or {}
    price = meta.get("regularMarketPrice")
    if price is None:
        raise RuntimeError(f"yahoo: no regularMarketPrice for {symbol}")
    # 24h change: last close vs the previous close in the returned
    # 5-day series (self-consistent — verified 2026-12-12: AAPL Fri
    # close 338.65 vs Thu close 341.43 = -0.81%, matching Yahoo's own
    # regularMarketChangePercent). Do NOT use meta.chartPreviousClose:
    # it is stale here (345.87, matching no close in the window) and
    # gave a wrong -2.09%. Fallbacks: Yahoo's own percent, then
    # chartPreviousClose.
    change = None
    closes = ((result[0].get("indicators") or {}).get("quote") or [{}])[0].get("close") or []
    closes = [c for c in closes if c is not None]
    if len(closes) >= 2:
        change = round((float(closes[-1]) - float(closes[-2])) / float(closes[-2]) * 100, 2)
    elif meta.get("regularMarketChangePercent") is not None:
        change = round(float(meta["regularMarketChangePercent"]), 2)
    elif meta.get("chartPreviousClose"):
        prev_close = meta["chartPreviousClose"]
        change = round((float(price) - float(prev_close)) / float(prev_close) * 100, 2)
    now = int(time.time())
    regular = (meta.get("currentTradingPeriod") or {}).get("regular") or {}
    start, end = regular.get("start"), regular.get("end")
    market_open = bool(start and end and start <= now < end)
    return {
        "symbol": symbol,
        "price_usd": float(price),
        "change_24h_pct": change,
        "market_open": market_open,
        "as_of": int(meta.get("regularMarketTime") or now),
        "source": "yahoo",
        "fetched_at": now,
    }


def fetch_live_stock(symbol: str) -> dict:
    """Live stock price, cheapest path first: fresh cache, Yahoo
    query1, Yahoo query2. Raises the last feed error if every source
    fails — the caller must treat that as 'do not settle'."""
    last_error = None
    for host in YAHOO_HOSTS:
        try:
            return _cached_fetch(f"stock:{symbol}",
                                 lambda h=host: _fetch_yahoo_stock(symbol, h))
        except Exception as exc:  # 429 / 5xx / timeout / bad payload: next host
            last_error = exc
            continue
    raise RuntimeError(f"all stock sources failed: {last_error}")


def fetch_top_memecoin() -> dict:
    """Top memecoin by 24h volume, from CoinGecko coins/markets
    (category meme-token, order volume_desc, first entry). Raises if
    the feed fails or returns no coins."""
    def _fetch():
        qs = urllib.parse.urlencode({
            "vs_currency": "usd",
            "category": "meme-token",
            "order": "volume_desc",
            "per_page": 1,
            "page": 1,
            "price_change_percentage": "24h",
        })
        data = http_get_json(f"{COINGECKO_MARKETS}?{qs}")
        if not data:
            raise RuntimeError("coingecko: empty meme-token list")
        entry = data[0]
        return {
            "name": entry["name"],
            "symbol": str(entry["symbol"]).upper(),
            "price_usd": entry["current_price"],
            "change_24h_pct": round(entry.get("price_change_percentage_24h") or 0.0, 2),
            "volume_24h_usd": entry.get("total_volume"),
            "source": "coingecko",
            "fetched_at": int(time.time()),
        }
    return _cached_fetch("memecoin:top", _fetch)


def fetch_fear_greed() -> dict:
    """Crypto Fear & Greed index from api.alternative.me/fng (no key).
    Returns value 0-100, the label (e.g. "Extreme Fear") and the
    index timestamp. Raises if the feed fails."""
    def _fetch():
        data = http_get_json(FEAR_GREED_URL)
        entries = data.get("data") or []
        if not entries:
            raise RuntimeError("alternative.me: empty fear-greed data")
        entry = entries[0]
        return {
            "value": int(entry["value"]),
            "label": entry["value_classification"],
            "timestamp": int(entry["timestamp"]),
            "source": "alternative.me",
            "fetched_at": int(time.time()),
        }
    return _cached_fetch("fear-greed", _fetch)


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


def verify_v2_via_facilitator(payment_payload: dict, requirements: dict):
    """Verify only, x402 v2: ask the PayAI facilitator to check the
    signed v2 payload (PaymentPayload: {"x402Version": 2, "accepted":
    {...}, "payload": {...}}). No funds move here. Returns
    (ok: bool, error: str | None). The payload is settled separately,
    after the price has been fetched — same order as v1.

    The request body mirrors v1 with x402Version 2. If the facilitator
    ever rejects the v2 shape itself (HTTP 400 / parse error rather
    than isValid:false), the v2 flow is broken at the facilitator, not
    at the buyer — the local test suite checks exactly this.
    """
    body = {
        "x402Version": 2,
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


def settle_v2_via_facilitator(payment_payload: dict, requirements: dict):
    """Settle a previously verified v2 payload. Returns (ok, receipt, error).

    Call only after the price is in hand — this is the step that moves
    the buyer's money, so it must be the last thing before serving data.
    The v2 SettlementResponse carries success / transaction / network /
    payer (and amount); the handler maps it onto the same 200 response
    shape as v1.
    """
    body = {
        "x402Version": 2,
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
            "version": "0.4.0",
            "description": (
                "Live market data in USD, paid per query in USDC via "
                "x402 — DUAL-STACK v1 + v2, two rails: Solana (payTo = "
                "owner's Solana wallet) and Base (payTo = owner's Base "
                "0x wallet). Four paid endpoints, all $0.002 USDC per "
                "query: GET /v1/crypto/price (live crypto price), "
                "GET /v1/stocks/price (live US stock price, Yahoo "
                "Finance), GET /v1/memecoin/top (top memecoin by 24h "
                "volume, CoinGecko), GET /v1/market/fear-greed (Crypto "
                "Fear & Greed index, alternative.me). Each without "
                "payment returns HTTP 402: the v1 JSON body (x402Version "
                "1, accepts) plus the PAYMENT-REQUIRED header carrying "
                "the base64 v2 PaymentRequired object (x402Version 2, "
                "CAIP-2 networks, amount, input/output schemas). Repeat "
                "the request with an X-PAYMENT header (v1) or a "
                "PAYMENT-SIGNATURE header (v2) carrying the signed "
                "payment to receive the data; the 200 response carries "
                "X-PAYMENT-RESPONSE and PAYMENT-RESPONSE settlement "
                "headers. Price: $0.002 USDC per query, either rail, "
                "either version."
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
                            "description": (
                                "Payment required — dual-stack: v1 JSON body "
                                "(x402Version 1, accepts: Solana USDC and "
                                "Base USDC) plus the PAYMENT-REQUIRED header "
                                "with the base64 v2 PaymentRequired object "
                                "(x402Version 2, CAIP-2 networks, amount, "
                                "input/output schemas)."
                            ),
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
            "/v1/stocks/price": {
                "get": {
                    "summary": "Live US stock price in USD (x402 paid)",
                    "description": (
                        "Live price from the Yahoo Finance chart API. "
                        "Outside US market hours the price returned is "
                        "the last close and market_open is false — a "
                        "price is never invented."
                    ),
                    "parameters": [
                        {
                            "name": "symbol",
                            "in": "query",
                            "required": True,
                            "schema": {"type": "string", "enum": sorted(STOCK_SYMBOLS)},
                        },
                    ],
                    "responses": {
                        "200": {
                            "description": "Live stock price JSON for a paid query.",
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "#/components/schemas/StockPriceResponse"}
                                }
                            },
                        },
                        "400": {"description": "Unknown symbol — no price is invented."},
                        "402": {
                            "description": (
                                "Payment required — dual-stack: v1 JSON body "
                                "(x402Version 1, accepts: Solana USDC and "
                                "Base USDC) plus the PAYMENT-REQUIRED header "
                                "with the base64 v2 PaymentRequired object "
                                "(x402Version 2, CAIP-2 networks, amount, "
                                "input/output schemas)."
                            ),
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "#/components/schemas/PaymentRequired"}
                                }
                            },
                        },
                        "503": {
                            "description": "Stock feed unavailable — payment not taken, retry later.",
                        },
                    },
                }
            },
            "/v1/memecoin/top": {
                "get": {
                    "summary": "Top memecoin by 24h volume (x402 paid)",
                    "description": (
                        "Top memecoin by 24h trading volume from "
                        "CoinGecko coins/markets (category meme-token, "
                        "order volume_desc). No parameters."
                    ),
                    "responses": {
                        "200": {
                            "description": "Top memecoin JSON for a paid query.",
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "#/components/schemas/MemecoinTopResponse"}
                                }
                            },
                        },
                        "402": {
                            "description": (
                                "Payment required — dual-stack: v1 JSON body "
                                "(x402Version 1, accepts: Solana USDC and "
                                "Base USDC) plus the PAYMENT-REQUIRED header "
                                "with the base64 v2 PaymentRequired object "
                                "(x402Version 2, CAIP-2 networks, amount, "
                                "input/output schemas)."
                            ),
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "#/components/schemas/PaymentRequired"}
                                }
                            },
                        },
                        "503": {
                            "description": "Memecoin feed unavailable — payment not taken, retry later.",
                        },
                    },
                }
            },
            "/v1/market/fear-greed": {
                "get": {
                    "summary": "Crypto Fear & Greed index (x402 paid)",
                    "description": (
                        "Crypto Fear & Greed index (value 0-100 + label) "
                        "from api.alternative.me/fng. No parameters."
                    ),
                    "responses": {
                        "200": {
                            "description": "Fear & Greed JSON for a paid query.",
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "#/components/schemas/FearGreedResponse"}
                                }
                            },
                        },
                        "402": {
                            "description": (
                                "Payment required — dual-stack: v1 JSON body "
                                "(x402Version 1, accepts: Solana USDC and "
                                "Base USDC) plus the PAYMENT-REQUIRED header "
                                "with the base64 v2 PaymentRequired object "
                                "(x402Version 2, CAIP-2 networks, amount, "
                                "input/output schemas)."
                            ),
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "#/components/schemas/PaymentRequired"}
                                }
                            },
                        },
                        "503": {
                            "description": "Fear & Greed feed unavailable — payment not taken, retry later.",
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
                "StockPriceResponse": {
                    "type": "object",
                    "properties": {
                        "symbol": {"type": "string"},
                        "price_usd": {"type": "number"},
                        "change_24h_pct": {"type": "number"},
                        "market_open": {"type": "boolean"},
                        "as_of": {"type": "integer"},
                        "source": {"type": "string", "enum": ["yahoo"]},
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
                "MemecoinTopResponse": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string"},
                        "symbol": {"type": "string"},
                        "price_usd": {"type": "number"},
                        "change_24h_pct": {"type": "number"},
                        "volume_24h_usd": {"type": "number"},
                        "source": {"type": "string", "enum": ["coingecko"]},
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
                "FearGreedResponse": {
                    "type": "object",
                    "properties": {
                        "value": {"type": "integer"},
                        "label": {"type": "string"},
                        "timestamp": {"type": "integer"},
                        "source": {"type": "string", "enum": ["alternative.me"]},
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

    Lists the four paid resources this origin serves, with the exact
    payment terms from the live 402 response — built by the same
    payment_requirements_all() / payment_requirements_v2_all() helpers,
    so it cannot drift from the 402. Both rails are listed, in both
    protocol versions: v1 fields (x402Version 1, accepts) and v2
    fields (paymentRequiredV2, acceptsV2, networksV2). The top-level
    resource/accepts fields keep describing the crypto endpoint for
    backwards compatibility; "resources" / "endpoints" list all four.
    The "service" and "extensions.bazaar" blocks publish the Bazaar
    discovery metadata: the endpoint is discoverable, but cataloging
    only happens when a payment carrying the extension settles through
    a Bazaar-enabled facilitator (PayAI lists "bazaar" in its
    /supported extensions).
    """
    resource_url = f"https://{host}/v1/crypto/price?symbol=BTC"
    accepts = payment_requirements_all(resource_url)
    accepts_v2 = payment_requirements_v2_all(resource_url)
    # All four paid resources, each with its own accepts (Base first,
    # Solana second, same as the live 402) and v2 accepts — built by
    # the same helpers as the 402, so discovery cannot drift from it.
    all_resources = [
        f"https://{host}/v1/crypto/price?symbol=BTC",
        f"https://{host}/v1/stocks/price?symbol=AAPL",
        f"https://{host}/v1/memecoin/top",
        f"https://{host}/v1/market/fear-greed",
    ]
    resources = [
        {
            "method": "GET",
            "resource": url,
            "description": ENDPOINT_DESCRIPTIONS[_endpoint_from_resource(url)],
            "price_usdc": PRICE_BASE_UNITS / 1_000_000,
            "accepts": payment_requirements_all(url),
            "acceptsV2": payment_requirements_v2_all(url),
            "paymentRequiredV2": payment_required_v2(url),
        }
        for url in all_resources
    ]
    return {
        "x402Version": 1,
        "x402Versions": [1, 2],
        "name": "AgentPay Markets",
        "description": (
            "Live market data in USD, paid per query in USDC via x402 — "
            "dual-stack v1 + v2, two rails: Solana and Base. Four paid "
            "endpoints, all $0.002 USDC per query: live crypto price, "
            "live US stock price, top memecoin by 24h volume, Crypto "
            "Fear & Greed index."
        ),
        "resource": resource_url,
        "accepts": accepts,
        "accepted": accepts,
        "networks": [NETWORK, BASE_NETWORK],
        "networksV2": [SOLANA_NETWORK_V2, BASE_NETWORK_V2],
        # v2: the canonical PaymentRequired object (same shape as the
        # PAYMENT-REQUIRED header on the live 402), plus the v2 accepts
        # entries on their own for catalogs that read them flat.
        "paymentRequiredV2": payment_required_v2(resource_url),
        "acceptsV2": accepts_v2,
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
        "endpoints": resources,
        "resources": resources,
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

    def _send_payment_required(self, resource_url: str, error: str | None = None):
        """Dual-stack 402: the v1 JSON body (proven v1 flow) PLUS the
        PAYMENT-REQUIRED header carrying the base64 v2 PaymentRequired
        object. Every 402 from this server carries both, so v1 clients
        keep working and v2 clients (and x402scan) see v2."""
        status, body = payment_required_response(resource_url)
        if error:
            body["error"] = f"Payment required ({error})"
        self._send(status, body, payment_required_headers(resource_url, error))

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
                "x402Versions": [1, 2],
                "networks": [NETWORK, BASE_NETWORK],
                "networksV2": [SOLANA_NETWORK_V2, BASE_NETWORK_V2],
                "base": {
                    "network": BASE_NETWORK,
                    "asset": "USDC",
                    "assetAddress": BASE_USDC,
                    "payTo": BASE_PAY_TO,
                    "facilitator": FACILITATOR_URL,
                },
                "endpoints": [
                    "/v1/crypto/price",
                    "/v1/stocks/price",
                    "/v1/memecoin/top",
                    "/v1/market/fear-greed",
                ],
            })
            return

        if parsed.path == "/openapi.json":
            self._send(200, openapi_document(host))
            return

        if parsed.path == "/.well-known/x402":
            self._send(200, x402_discovery_document(host))
            return

        # --- Paid endpoints: all $0.002 USDC, same verify -> fetch ->
        # settle order, same dual-stack 402. A missing ?symbol= defaults
        # to BTC (crypto) / SPY (stocks) so directory health probes that
        # hit the bare path see the 402 challenge, not a 400; a symbol
        # that IS given but unknown still gets 400, never an invented
        # price. The shared paid flow lives in _handle_paid below.
        query = urllib.parse.parse_qs(parsed.query)
        if parsed.path == "/v1/crypto/price":
            symbol = (query.get("symbol") or ["BTC"])[0].upper()
            if symbol not in SYMBOLS:
                self._send(400, {
                    "error": "unknown symbol",
                    "supported": sorted(SYMBOLS),
                })
                return
            resource_url = f"http://{host}{parsed.path}?symbol={symbol}"
            self._handle_paid(
                resource_url, query,
                lambda: fetch_live_price(symbol),
                "price feed unavailable — payment not taken, please retry",
            )
            return

        if parsed.path == "/v1/stocks/price":
            symbol = (query.get("symbol") or ["SPY"])[0].upper()
            if symbol not in STOCK_SYMBOLS:
                self._send(400, {
                    "error": "unknown symbol",
                    "supported": sorted(STOCK_SYMBOLS),
                })
                return
            resource_url = f"http://{host}{parsed.path}?symbol={symbol}"
            self._handle_paid(
                resource_url, query,
                lambda: fetch_live_stock(symbol),
                "stock feed unavailable — payment not taken, please retry",
            )
            return

        if parsed.path == "/v1/memecoin/top":
            resource_url = f"http://{host}{parsed.path}"
            self._handle_paid(
                resource_url, query, fetch_top_memecoin,
                "memecoin feed unavailable — payment not taken, please retry",
            )
            return

        if parsed.path == "/v1/market/fear-greed":
            resource_url = f"http://{host}{parsed.path}"
            self._handle_paid(
                resource_url, query, fetch_fear_greed,
                "fear-greed feed unavailable — payment not taken, please retry",
            )
            return

        self._send(404, {"error": "not found"})

    def _handle_paid(self, resource_url: str, query: dict,
                     fetch_data, feed_error: str):
        """Shared paid-endpoint flow for all four endpoints: collect a
        payment (X-PAYMENT v1 / PAYMENT-SIGNATURE v2 / direct
        ?payment_signature=), verify it (no funds move), fetch the
        data, and only then settle/record the payment. A buyer must
        never pay and get a 502 because a feed failed. fetch_data is a
        zero-arg callable returning the response dict (without the
        payment block); feed_error is the 503 message if it raises.
        The whole flow runs under one lock so a payment cannot be
        settled twice by two concurrent requests."""
        # Stable resource URL: symbol only, never the payment signature.
        all_requirements = payment_requirements_all(resource_url)
        all_requirements_v2 = payment_requirements_v2_all(resource_url)
        # The Solana v1 entry, used for direct (Solana-only) verification.
        # Facilitator payments use the entry matching the payload's network
        # — v1 ("solana"/"base") or v2 (CAIP-2) — picked below, at
        # verify/settle time.
        requirements = all_requirements[0]

        # --- Collect a payment, if one was supplied. ---
        # v2 clients send PAYMENT-SIGNATURE; v1 clients send X-PAYMENT.
        # A v2 object inside X-PAYMENT is also accepted (defensive: the
        # object's own x402Version field decides, not the header name).
        payment_payload = None
        payment_version = None
        for header_name, header_version in (("PAYMENT-SIGNATURE", 2), ("X-PAYMENT", 1)):
            raw = self.headers.get(header_name)
            if not raw:
                continue
            try:
                decoded = json.loads(base64.b64decode(raw).decode())
            except Exception:
                continue
            if isinstance(decoded, dict):
                payment_payload = decoded
                payment_version = decoded.get("x402Version") or header_version
                break
        if payment_payload is None:
            # Manual-test convenience: ?payment_signature=<tx signature>
            sig_param = (query.get("payment_signature") or [""])[0]
            if sig_param:
                payment_payload = {"scheme": "direct", "signature": sig_param}
                payment_version = 1

        if payment_payload is None:
            self._send_payment_required(resource_url)
            return

        # --- A payment was supplied. Order matters (2026-12-12 bug fix):
        # verify first (no funds move), then fetch the price, and only
        # then settle/record the payment. A buyer must never pay and get
        # a 502 because the price feed failed. The whole paid flow runs
        # under one lock so a payment cannot be settled twice by two
        # concurrent requests.
        with _PAYMENT_LOCK:
            # --- x402 v2 ---
            # Direct mode has no v2 path (on-chain verification is
            # Solana-only and v1-shaped); refuse cleanly instead of
            # misrouting the payload into the v1 direct checker.
            active_requirements = requirements
            if payment_version == 2:
                if self.direct_mode:
                    self._send_payment_required(
                        resource_url,
                        "direct mode does not support x402 v2 payments",
                    )
                    return
                # Route by the network of the requirements the client
                # accepted (PaymentPayload.accepted.network, CAIP-2).
                # CAIP-2 ids are case-sensitive: the Solana genesis hash
                # is base58 ("5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp"), so the
                # network must NOT be lowercased before matching (that
                # bug routed every v2 Solana payment to "unsupported
                # payment network"). Exact match first; a case-insensitive
                # fallback is kept only because settlement uses OUR
                # canonical requirements object, never the client's copy.
                accepted = payment_payload.get("accepted") or {}
                network = str(accepted.get("network") or "")
                matched = next(
                    (r for r in all_requirements_v2
                     if r["network"] == network
                     or r["network"].lower() == network.lower()),
                    None,
                )
                if matched is None:
                    self._send_payment_required(
                        resource_url, "unsupported payment network"
                    )
                    return
                active_requirements = matched
                ok, error = verify_v2_via_facilitator(payment_payload, matched)
                if not ok:
                    self._send_payment_required(resource_url, error)
                    return
                is_direct = False
            # Direct payloads ({"scheme": "direct", "signature": ...}) are
            # verified on-chain in any mode; anything else goes to the
            # facilitator, unless the server runs in --direct mode.
            # Direct verification is Solana-only: there is no direct
            # on-chain path for Base (its payments go through the
            # facilitator, which settles v1 exact on "base").
            elif payment_payload.get("scheme") == "direct" or self.direct_mode:
                signature = payment_payload.get("signature") or ""
                ok, error = verify_direct_on_chain(signature, requirements)
                if not ok:
                    self._send_payment_required(resource_url, error)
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
                    self._send_payment_required(
                        resource_url, "unsupported payment network"
                    )
                    return
                active_requirements = matched
                ok, error = verify_via_facilitator(payment_payload, matched)
                if not ok:
                    self._send_payment_required(resource_url, error)
                    return
                is_direct = False

            # --- Data BEFORE settle. If the feed is down, the payment
            # is not taken: 503, and the buyer can retry.
            try:
                data = fetch_data()
            except Exception as exc:
                self._send(503, {
                    "error": feed_error,
                    "detail": str(exc),
                })
                return

            # --- Settle / record, only now that the data is in hand. ---
            if is_direct:
                if not record_direct_settlement(signature):
                    self._send_payment_required(
                        resource_url, "signature already used"
                    )
                    return
                receipt = {"success": True, "transaction": signature,
                           "network": NETWORK}
            elif payment_version == 2:
                ok, receipt, error = settle_v2_via_facilitator(
                    payment_payload, active_requirements
                )
                if not ok:
                    self._send_payment_required(resource_url, error)
                    return
            else:
                ok, receipt, error = settle_via_facilitator(
                    payment_payload, active_requirements
                )
                if not ok:
                    self._send_payment_required(resource_url, error)
                    return

        # --- Paid and settled. Serve the live data. ---
        # Both settlement headers: X-PAYMENT-RESPONSE (v1) and
        # PAYMENT-RESPONSE (v2) carry the same SettlementResponse.
        receipt_obj = {
            "success": True,
            "transaction": receipt.get("transaction"),
            "network": receipt.get("network", NETWORK),
            "payer": receipt.get("payer"),
            "amount": str(PRICE_BASE_UNITS),
        }
        receipt_header = _b64_json(receipt_obj)
        data["payment"] = {
            "amount_usdc": PRICE_BASE_UNITS / 1_000_000,
            "settled_tx": receipt.get("transaction"),
            "network": receipt.get("network", NETWORK),
        }
        self._send(200, data, {
            "X-PAYMENT-RESPONSE": receipt_header,
            "PAYMENT-RESPONSE": receipt_header,
        })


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
    print("  paid endpoints: /v1/crypto/price, /v1/stocks/price, /v1/memecoin/top, /v1/market/fear-greed")
    print("  x402: dual-stack v1 + v2 (PAYMENT-REQUIRED header, PAYMENT-SIGNATURE)")
    print(f"  mode: {'direct on-chain verification (Solana only, v1 only)' if args.direct else 'facilitator ' + FACILITATOR_URL}")
    print("  WARNING: reference implementation only — not deployed, no TLS.")
    print("  Replay protection is persisted in settled.json next to this file.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
