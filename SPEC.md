# AgentPay Markets — x402 payment layer: Solana (USDC) + Base (USDC)

Date: 2026-12-12. Status: live on Render (durable URL, see §11),
**not listed** anywhere; direct path proven on mainnet with a real
0.002 USDC payment; facilitator path SETTLES correctly (two real
payments reached the owner) but the server answered 502 because the
CoinGecko feed was rate-limited — fixed 2026-12-12 (fetch-before-settle
+ price cache + Binance fallback + discovery docs); needs a redeploy
and one fresh facilitator test. **Base rail added 2026-12-12 in
`server.py` (code only, tested locally, NOT yet deployed):** the 402
now offers Solana USDC and Base USDC side by side, both settled by the
PayAI facilitator, plus Bazaar discovery metadata. All facts about
facilitators below were checked live on 2026-12-12 (their public
`/supported` and `/health` endpoints). Prices and addresses are the project's own.

## 1. What we are selling

Live market data to AI agents, per query, paid in **USDC — on Solana
or on Base** (buyer's choice; same price on both rails):

| Endpoint | Price (USDC) | Price (base units, 6 decimals) |
|---|---|---|
| `GET /v1/crypto/price?symbol=BTC` | $0.002 | 2,000 |
| `GET /v1/crypto/price?symbol=ETH` | $0.002 | 2,000 |
| `GET /v1/stocks/price?symbol=SPY` | $0.002 | 2,000 |
| `GET /v1/memecoin/top` | $0.002 | 2,000 |
| `GET /v1/market/fear-greed` | $0.002 | 2,000 |
| `GET /v1/market/overview` | — | — |

All four live endpoints cost the same $0.002 USDC per query. (The
earlier draft priced stocks at $0.005 and memecoins at $0.010 — those
were never built at those prices; TRACK A on 2026-12-12 built all
three new endpoints at $0.002, same as crypto. The planned paths also
changed: `/v1/stocks/quote` → `/v1/stocks/price`,
`/v1/memecoins/top` → `/v1/memecoin/top`. `/v1/market/overview`
is still not built.)

Receiving wallets (public addresses, given by the owner on 2026-12-12):

| Rail | Network (x402 v1) | Receiving address | Asset |
|---|---|---|---|
| Solana | `solana` | `wSUN3w2Jj4daKDtejoS9Xj5z81HeoWZznJvEFeJhkVu` | USDC mint `EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v` (6 decimals) |
| Base | `base` | `0x5101fcdb7f9b13674b582a0ea622652783121873` | USDC on Base `0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913` (6 decimals) |

The Base address is the owner's EVM address (same key as his
Ethereum address — EVM chains share one address per key). Verified
format 2026-12-12 (0x + 40 hex); 0 ETH balance on Base at check time,
which is fine for receiving — a payee needs no ETH to receive USDC.
Never share the seed phrase or private key of either wallet with
anyone, including this project. Only the public addresses above are
used, in the open, in the 402 responses.

## 2. Does x402 support Solana? Yes — but not through Coinbase's facilitator

The x402 protocol (v1, scheme `exact`) supports Solana natively. On Solana the buyer
does **not** sign an EIP-3009 authorization like on EVM. Instead the buyer signs an
SPL `transferChecked` transaction moving USDC from their token account to `payTo`,
and the facilitator's fee payer pays the SOL transaction fee, so the buyer needs
USDC only, no SOL. The facilitator verifies the signed payload and settles it
on-chain, then the server serves the data.

### Facilitators — checked live 2026-12-12

| Facilitator | URL | Solana mainnet (`solana`, v1 `exact`) | Base mainnet (`base`, v1 `exact`) | Verdict |
|---|---|---|---|---|
| **PayAI** | `https://facilitator.payai.network` | **Yes.** `/supported` lists v1 `exact` on `solana`, fee payer `CjNFTjvBhbJJd2B5ePPMHRLx1ELZpa8dwQgGL727eKww`. `/health` returns `{"status":"ok"}`. | **Yes.** `/supported` lists v1 `exact` on `base` (and v2 `exact` on `eip155:8453`). Its `extensions` list includes `bazaar`. | **Use this one for both rails.** Also runs the PayAPI Market / Bazaar catalog, so a working endpoint can be listed there. |
| **Coinbase CDP / x402.org** | `https://x402.org/facilitator` | **No, for v1 mainnet.** `/supported` lists v1 `exact` only on `base-sepolia` and `solana-devnet`. **No, for v2 mainnet either** (re-checked live 2026-12-12 ~13:15 CET): v2 `exact` is listed only on `eip155:84532` (Base Sepolia) and `solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1` — that is Solana **devnet's** genesis hash, not mainnet. There is no `eip155:8453` and no `solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp` entry at all. | **No — neither v1 nor v2.** `/supported` lists Base only as `base-sepolia` (v1) and `eip155:84532` (v2). There is no `base` (v1) and no `eip155:8453` (v2) entry at all. | Do **not** use for Base mainnet. This is the gap the task asked to check: Coinbase cannot settle Base mainnet today, so the CDP facilitator cannot be the Base rail and cannot index us in the Coinbase Bazaar via a Base settlement. Use it only to test on `base-sepolia` / `solana-devnet`. |
| **Consensus** | `https://facilitator.canister.software` | Yes — v2 `exact` on `solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp` (mainnet) and `solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1` (devnet), fee payer `J6EHzeiWxrffitfscuaZty9A9AKQVPte7G9VEoHubuGw`. | Not checked — v2 only, not needed while PayAI works. | Backup option (v2 only). |
| **Meridian** | on-chain program `Ro6hz1smrm5zDh73849eDqKna9dE1EkPsWekAB5rBWm` | Live on mainnet-beta, settles USDC via `transfer_with_authorization`. | — | A Solana-native program, not a hosted facilitator API. More work, no hosted verify/settle REST. Not needed while PayAI works. |
| **tiny.place** | `https://api.tiny.place` | Settles on Solana in SOL or USDC, with its own signed-authorization format. | — | A marketplace facilitator, not a generic x402 facilitator for our own endpoints. Not used. |

**Conclusion: the standard, working path is x402 v1 + PayAI facilitator,
for Solana mainnet AND for Base mainnet.** No account, no API key, no
private key is needed on the server side. The server never holds a
wallet and never pays gas. The Coinbase CDP facilitator settles
neither Solana mainnet nor Base mainnet on v1 — it is testnet-only
for both (base-sepolia, solana-devnet).

### Facilitators on x402 v2 — checked live 2026-12-12 ~13:15 CET

| Facilitator | Solana mainnet v2 `exact` | Base mainnet v2 `exact` | Verdict |
|---|---|---|---|
| **PayAI** | **Yes.** `/supported` lists v2 `exact` on `solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp`, fee payer `CjNFTjvBhbJJd2B5ePPMHRLx1ELZpa8dwQgGL727eKww` (same as v1). Also v2 `batch-settlement` (experimental) on the same network. | **Yes.** `/supported` lists v2 `exact` on `eip155:8453` (and v2 `batch-settlement`, experimental). | **Use this one for v2 on both rails.** |
| **Coinbase CDP / x402.org** | **No.** v2 `exact` only on `solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1` (devnet). | **No.** v2 `exact` only on `eip155:84532` (Base Sepolia). | Not usable for mainnet on either version. |
| **Consensus** | Yes — v2 `exact` on `solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp` (mainnet), fee payer `J6EHzeiWxrffitfscuaZty9A9AKQVPte7G9VEoHubuGw`. | Not checked — v2 only, not needed while PayAI works. | Backup option (v2 only). |

**Conclusion for v2: PayAI again, on both rails.** The server's v2
verify/settle calls go to the same PayAI URL as v1, with
`x402Version: 2` in the request body. No v2 facilitator gap blocks
either rail — the only unproven part is a real funded v2 payment
(see §6).

## 3. The payment flow (x402 v1, Solana)

```
Agent (buyer)                    AgentPay server                 PayAI facilitator
     |                                |                                |
     |  GET /v1/crypto/price?symbol=BTC |                                |
     | ------------------------------->|                                |
     |                                |                                |
     |  402 + accepts[]               |                                |
     | <-------------------------------|                                |
     |  (builds SPL transferChecked,   |                                |
     |   signs it with buyer wallet,   |                                |
     |   fee payer = facilitator)      |                                |
     |                                |                                |
     |  GET ... + X-PAYMENT header     |                                |
     | ------------------------------->|  POST /verify {paymentPayload,|
     |                                |   paymentRequirements}         |
     |                                | ------------------------------>|
     |                                |  {isValid: true}               |
     |                                | <------------------------------|
     |                                |  POST /settle (same body)      |
     |                                | ------------------------------>|
     |                                |  {success, transaction, network}|
     |                                | <------------------------------|
     |  200 + live price JSON          |                                |
     |  (+ X-PAYMENT-RESPONSE header   |                                |
     |   with settlement receipt)      |                                |
     | <-------------------------------|                                |
```

### 3.1 The 402 response

`GET /v1/crypto/price?symbol=BTC` without payment returns **HTTP 402** with a JSON
body (x402 v1 shape). `maxAmountRequired` is in USDC base units (6 decimals).
Since 2026-12-12 the 402 lists **two** `accepts` entries — Solana first,
Base second — same price ($0.002), same endpoint. Each entry carries the
Bazaar discovery info for its rail in the v1 `outputSchema` field (see §3.4).

```json
{
  "x402Version": 1,
  "error": "Payment required",
  "accepts": [
    {
      "scheme": "exact",
      "network": "solana",
      "maxAmountRequired": "2000",
      "resource": "https://api.agentpay.markets/v1/crypto/price?symbol=BTC",
      "description": "Live BTC price in USD — AgentPay Markets",
      "mimeType": "application/json",
      "payTo": "wSUN3w2Jj4daKDtejoS9Xj5z81HeoWZznJvEFeJhkVu",
      "maxTimeoutSeconds": 60,
      "asset": "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v",
      "extra": {
        "name": "USDC",
        "version": "2",
        "feePayer": "CjNFTjvBhbJJd2B5ePPMHRLx1ELZpa8dwQgGL727eKww"
      },
      "outputSchema": { "...": "Bazaar discovery info, see §3.4" }
    },
    {
      "scheme": "exact",
      "network": "base",
      "maxAmountRequired": "2000",
      "resource": "https://api.agentpay.markets/v1/crypto/price?symbol=BTC",
      "description": "Live BTC price in USD — AgentPay Markets",
      "mimeType": "application/json",
      "payTo": "0x5101fcdb7f9b13674b582a0ea622652783121873",
      "maxTimeoutSeconds": 60,
      "asset": "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913",
      "extra": {
        "name": "USD Coin",
        "version": "2"
      },
      "outputSchema": { "...": "Bazaar discovery info, see §3.4" }
    }
  ]
}
```

Notes:
- `network` is the string `solana` (mainnet) or `base` (mainnet) in v1. In v2
  they are `solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp` and `eip155:8453`.
- Solana `extra.feePayer` is the PayAI sponsor that pays the SOL fee, taken from
  PayAI's live `/supported` response. It must be re-read from `/supported`
  at deploy time, not hard-coded forever — the facilitator can rotate it.
- Base `extra.name` is exactly `"USD Coin"`: PayAPI Market requires that
  string on Base USDC ("a URL that does not already answer a Base x402
  challenge is refused on the spot").
- `maxTimeoutSeconds: 60` — the signed payment is only valid for 60 seconds.
- The server routes a payment to the rail its payload names
  (`paymentPayload.network`): `"solana"` → the Solana requirements,
  `"base"` → the Base requirements. An unknown network is refused with 402.

### 3.2 What the buyer's agent must send

The agent retries the same request with an `X-PAYMENT` header carrying a
base64-encoded JSON payment payload, x402 v1 Solana shape:

```json
{
  "x402Version": 1,
  "scheme": "exact",
  "network": "solana",
  "payload": {
    "transaction": "<base64-encoded, buyer-signed Solana transaction>"
  }
}
```

The signed transaction is a Solana transaction (v0 or legacy) containing an
SPL `transferChecked` of `maxAmountRequired` base units of the USDC mint from
the buyer's associated token account to the `payTo` address, with the
facilitator's `feePayer` as fee payer. Standard x402 client libraries
(`x402-fetch`, `@coinbase/x402`, the PayAI / Synapse client SDKs) build and
sign this automatically from the 402 response — the agent author does not
hand-craft it. Reference clients that already do this: `nirholas/x402-research`
and `nirholas/x402-activities` (open-source Express servers selling data over
x402 on Solana + Base).

### 3.2b The Base rail (EVM, EIP-3009)

On Base the buyer does **not** sign a Solana transaction. Instead the
buyer signs an **EIP-3009 `transferWithAuthorization`** (EIP-712) that
authorizes a transfer of `maxAmountRequired` base units of Base USDC
(`0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913`) to the Base `payTo`
address. The v1 payload shape:

```json
{
  "x402Version": 1,
  "scheme": "exact",
  "network": "base",
  "payload": {
    "signature": "0x...",
    "authorization": {
      "from": "0x<buyer>",
      "to": "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913",
      "value": "2000",
      "validAfter": "0",
      "validBefore": "<unix timestamp>",
      "nonce": "0x<32 random bytes>"
    }
  }
}
```

The server forwards the payload unchanged to the PayAI facilitator
(`POST /verify`, then `POST /settle`, same endpoints and body shape as
the Solana rail — only `paymentRequirements.network` differs). The
facilitator submits the authorized transfer on-chain and pays the Base
gas itself, so the buyer needs USDC only, no ETH, to pay. Standard x402
client libraries build and sign this automatically from the 402 response.
**Direct mode (`--direct`) is Solana-only**: there is no direct on-chain
verification path for Base in `server.py` — a Base payment always goes
through the facilitator. A Base payload sent to a server running in
`--direct` mode is refused with 402.

### 3.3 How the server verifies the payment

**Primary path (used in `server.py`): the facilitator.** The server forwards
the `X-PAYMENT` payload and the payment requirements to the facilitator:

- `POST https://facilitator.payai.network/verify`
  → `{ "isValid": true }` or `{ "isValid": false, "invalidReason": "..." }`.
  No funds move.
- `POST https://facilitator.payai.network/settle`
  → `{ "success": true, "transaction": "<signature>", "network": "solana" }`.
  Idempotent: re-submitting the same body returns the original outcome, so a
  client retry cannot double-pay.
- On success the server serves the data and returns the settlement receipt in
  the `X-PAYMENT-RESPONSE` header (base64 JSON: success, transaction,
  network, payer).

The server never sees a private key, never signs anything, and never holds
funds. The facilitator cannot move funds the buyer did not authorize.

**Fallback path (in `server.py`, `--direct` mode): direct on-chain
verification.** If the facilitator is down, the server can verify a submitted
Solana transaction signature itself against a public RPC endpoint
(`https://api.mainnet-beta.solana.com`, no key):

1. `getTransaction(signature, {encoding: "jsonParsed", maxSupportedTransactionVersion: 0})`
2. Require: `meta.err == null`, confirmation status `finalized` (or at
   least `confirmed` — see risks), and the transaction contains a
   `transferChecked` instruction on the Token program with:
   - `mint == EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v`
   - `destination` token account owned by `wSUN3w2Jj4daKDtejoS9Xj5z81HeoWZznJvEFeJhkVu`
   - `tokenAmount >= maxAmountRequired`
3. Require the signature has **not been used before** (replay protection):
   keep a persistent set of settled signatures; reject duplicates.
4. Require the transaction's `blockTime` is recent (e.g. within the last
   10 minutes) so an old payment cannot be replayed for a new query.

This fallback settles nothing itself — it only accepts a payment the buyer
already broadcast. It is weaker than the facilitator path (no atomic
verify-then-settle, no fee-payer sponsorship, the buyer must pay their own
SOL fee and must create the recipient's token account first if missing) and
is meant for testing and emergencies, not as the main production path.
It is Solana-only: there is no direct path for Base.

### 3.4 Bazaar discovery metadata — what we declare, what it does NOT do

Source: the x402 Bazaar extension spec (`@x402/extensions/bazaar`,
`docs.x402.org/extensions/bazaar`), read 2026-12-12.

How cataloging works:
1. The **server declares** discovery metadata on its route: each 402
   accepts entry carries it in the v1 `outputSchema` field (`input`:
   HTTP method + query params; `output`: JSON schema + a real example),
   and `/.well-known/x402` publishes it again plus service metadata
   (`serviceName` "AgentPay Markets", tags `crypto`, `stocks`,
   `memecoin`, `market-data`, `x402`). In v1 there is no sanctioned
   place for serviceName/tags inside the 402 body itself, so they live
   in the discovery document, not in the 402.
2. The **paying client must echo** the extension into the payment
   payload. A server-side declaration alone catalogs nothing if no
   paying client echoes it.
3. The **facilitator catalogs** the resource when a payment carrying
   the extension **settles** through it (verify alone is not enough).
   It may answer with an `EXTENSION-RESPONSES` header
   (`bazaar.status`: `success` / `processing` / `rejected` +
   `rejectedReason`). Its absence carries no signal — some facilitators
   do not emit the header at all.
4. Cataloging is a **facilitator implementation detail**. PayAI lists
   `bazaar` in its live `/supported` extensions, so a payment settled
   through PayAI can land in PayAI's catalog (PayAPI Market / Bazaar).
   The **Coinbase Bazaar** (Agentic.Market) is the CDP facilitator's
   catalog: it only indexes payments settled through the CDP
   facilitator, which settles neither Solana mainnet nor Base mainnet
   today (see §2) — so Coinbase Bazaar indexing is **not achievable
   right now**, and nothing in this repo claims otherwise. If the CDP
   facilitator later adds mainnet settlement, a payment settled through
   it (on either rail) is what would index us there.

What is true today (2026-12-12): the metadata is declared in
`server.py` (both accepts entries + `/.well-known/x402`), tested
locally. **No listing exists anywhere** — no payment carrying the
extension has ever settled, so no facilitator has cataloged anything.

### 3.5 x402 v2 — dual-stack (added 2026-12-12, code only, not yet deployed)

Why: x402scan refused the resubmitted listing with `"x402 v1 response
detected — migrate to v2 spec"` (see §12). The server now speaks v1
**and** v2 at the same time (dual-stack), so the proven v1 flow keeps
working while v2 clients and catalogs see v2.

What changed in v2 (spec: x402 Foundation, current version 2):
- The canonical requirements move from the 402 JSON body into the
  **`PAYMENT-REQUIRED` response header** (base64 `PaymentRequired`).
  The body keeps the v1 JSON for v1 clients (the reference client
  reads the header for v2 and falls back to the v1 body).
- **`PAYMENT-SIGNATURE`** replaces `X-PAYMENT` (base64
  `PaymentPayload`: `{"x402Version": 2, "accepted": {...chosen
  requirements...}, "payload": {...}}`); **`PAYMENT-RESPONSE`**
  replaces `X-PAYMENT-RESPONSE` on the 200. The 200 from this server
  carries both settlement headers with the same settlement JSON.
- Networks are **CAIP-2** ids: Solana mainnet
  `solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp`, Base mainnet
  `eip155:8453`. The price field is **`amount`**, not
  `maxAmountRequired` (same value: `"2000"` = 0.002 USDC).
- Resource metadata moves into a top-level `resource` object
  (`url`, `description`, `mimeType`, `serviceName`, `tags`).
- The Bazaar extension moves to top-level `extensions.bazaar`
  (v1 carried it in `outputSchema`).
- Facilitator calls are the same shape with `x402Version: 2` in the
  request body; PayAI settles v2 `exact` on both mainnet rails (see
  §2). The verify → fetch price → settle order, the 45 s price cache
  and the Binance fallback are unchanged — a failed feed never takes
  payment, on either version.
- Routing: the server matches `PaymentPayload.accepted.network`
  against its v2 requirements. **CAIP-2 ids are case-sensitive** — the
  Solana genesis hash is base58, so the network is never lowercased
  before matching (an early version of this code lowercased it and
  every v2 Solana payment was refused as "unsupported payment
  network"; fixed and re-tested, see §7).
- `--direct` mode has no v2 path (on-chain verification is
  Solana-only and v1-shaped); a v2 payload in direct mode is refused
  with 402. The `?payment_signature=` manual-test path stays
  Solana-only, v1.

What the 402 carries now (verified locally, see §7):
- Body: `{"x402Version": 1, "accepts": [Solana v1, Base v1]}`.
- `PAYMENT-REQUIRED` header: base64
  `{"x402Version": 2, "resource": {...}, "accepts": [Solana v2, Base
  v2], "extensions": {"bazaar": {"discoverable": true, ...}}}` — each
  v2 accepts entry has `outputSchema` with `input` **and** `output`,
  which answers x402scan's `SCHEMA_INPUT_MISSING` /
  `SCHEMA_OUTPUT_MISSING` warnings.
- `/.well-known/x402` and `/openapi.json` describe both versions
  (`x402Versions: [1, 2]`, `acceptsV2`, `paymentRequiredV2`);
  `/health` reports `x402Versions: [1, 2]` and `networksV2`.

Unproven: a real funded v2 payment (no v2 buyer client exists yet;
`buyer.py` is v1-only). The v2 verify path was proven to reach the
live PayAI facilitator with bogus payloads (it returns its own
`invalidReason`, not a shape error) — see §7. A real v2 settlement
needs a v2-capable buyer; the reference TypeScript/Python x402 SDKs
speak v2 natively.

## 4. The receiving address — checked live 2026-12-12

- `wSUN3w2Jj4daKDtejoS9Xj5z81HeoWZznJvEFeJhkVu` decodes to a valid 32-byte
  Solana public key.
- **Correction 2026-12-12 (verified live): the address IS funded —
  0.01095536 SOL and a USDC token account with 1.959968 USDC.** The earlier
  „never funded" note referred to the *wrong* address the owner first
  sent (`GCduoPJg9GzwiynxtCeGYw1XMW7VsjYYDRAbVkCoYR2f`, 0 SOL, no USDC
  account — must NOT be used). No funding action is needed before the
  first real payment: the USDC associated token account already exists,
  so facilitator settlement can deliver straight into it.
- Never share the seed phrase or private key of this wallet with anyone,
  including this project. Only the public address above is used, in the
  open, in the 402 responses.

## 5. Reference implementation

Files in this folder:

- `server.py` — Python 3, **standard library only** (no pip installs). A
  small HTTP server that:
  - serves `GET /v1/crypto/price?symbol=BTC|ETH|SOL|DOGE|XRP|ADA` (live
    price from the public CoinGecko API, no key),
  - returns HTTP 402 with the payment requirements for **two rails**
    when no `X-PAYMENT` header is present: Solana USDC and Base USDC,
    same $0.002 price, both settled by the PayAI facilitator; the
    payment is routed to the rail its payload names (`network` field),
  - verifies + settles the payment through the PayAI facilitator, then
    returns the live price JSON,
  - supports `--direct` mode: verifies a submitted Solana transaction
    signature directly against the public Solana RPC instead of the
    facilitator (Solana rail only — Base has no direct path).
  - Run: `python3 server.py` (port 4021). Test: `curl localhost:4021/v1/crypto/price?symbol=BTC`
    → expect HTTP 402 with two `accepts` entries.
  - **Hardened 2026-12-12 ~13:00 CET:** direct on-chain verification
    now tries two public RPCs in order
    (`api.mainnet-beta.solana.com`, then `solana-rpc.publicnode.com`)
    with retry + exponential backoff on 429 / 5xx / timeouts /
    truncated reads (the public RPC returned HTTP 429 during the real
    mainnet test and made a valid payment look unpaid). Facilitator
    verify/settle retry once on transient errors. Replay protection is
    now **persistent**: settled signatures/payloads are stored in
    `settled.json` next to the server (atomic write), so a restart
    cannot re-accept an already redeemed payment. The file holds only
    public transaction signatures — no secrets.
  - **Fixed 2026-12-12 ~13:30 CET (settle-then-fetch bug):** the paid
    flow is now verify → fetch price → settle/record. A price-feed
    failure returns 503 with no payment taken, never a 502 after
    settling. Prices are cached 45 s; CoinGecko falls back to Binance
    (`api.binance.com`, then `api.binance.us` — .com geo-blocks US
    IPs, and Render runs in Oregon). Discovery documents added:
    `GET /openapi.json` and `GET /.well-known/x402`. Tested locally
    (see §7); NOT yet deployed — needs a push to GitHub (Render
    redeploys automatically from main).
  - **Base rail added 2026-12-12 (~14:00 CET), code only, tested
    locally, NOT yet deployed:** `server.py` now offers a second 402
    entry — USDC on Base, `payTo`
    `0x5101fcdb7f9b13674b582a0ea622652783121873`, same $0.002 price,
    settled by PayAI (v1 `exact` on `base`, checked live). The
    Coinbase CDP facilitator was checked live the same day and does
    NOT settle Base mainnet (v1: base-sepolia only; v2: eip155:84532
    only) — it is not used for either rail. Bazaar discovery metadata
    added: each 402 accepts entry carries `outputSchema` (v1 format),
    and `/.well-known/x402` publishes service metadata
    (`serviceName`, tags) plus `extensions.bazaar.discoverable: true`.
    Local tests (port 4041, no funds moved): no payment → 402 with
    both accepts entries (Solana + Base, correct payTo/asset/amount,
    `outputSchema` present on both); `/health` 200 mentioning both
    networks; `/openapi.json` and `/.well-known/x402` 200 mentioning
    both networks; bogus Base X-PAYMENT → 402 with the facilitator's
    own reason (`invalid_exact_evm_signature` — proving the Base rail
    reaches the live PayAI facilitator and it parses the Base
    requirements); bogus Solana X-PAYMENT → 402 (regression OK);
    unknown symbol → 400; `settled.json` unchanged by the bogus tests.
    Needs: push to GitHub (Render redeploys automatically) + a funded
    Base buyer test + resubmission to x402scan and PayAPI Market.
- `buyer.py` — the real x402 buyer client (needs the project's venv:
  `.venv/bin/python buyer.py ...`). Reads the 402, builds the canonical
  3-instruction exact-SVM transaction (SetComputeUnitLimit 8000,
  SetComputeUnitPrice 1, TransferChecked), partially signs it with the
  buyer keypair (fee-payer slot left empty for the facilitator), sends
  it as the `X-PAYMENT` header. `--dry-run` builds + signs only, sends
  nothing. See `BUYER-TEST.md` for the exact mainnet test procedure.
- `BUYER-TEST.md` — the facilitator-path test procedure (who pays, how
  much, expected results, error table).
- `MAINNET-TEST.md` — the direct-path test procedure (already proven).
- `E2E-TEST-LOG.md` — test journal.
- `settled.json` — persistent replay-protection store (public
  signatures only). Seeded with the real mainnet test payment of
  2026-12-12, already redeemed.

- `SPEC.md` — this file.

What `server.py` does **not** do: it is not on durable hosting (it runs
behind an ephemeral localhost.run tunnel), has no rate limiting, and it
fetches prices from CoinGecko's free public API (rate-limited, not a paid
market-data feed). All of those are deployment work, listed below.

## 6. What is proven vs unproven — honest status (updated 2026-12-12 ~13:00 CET)

**Proven (checked 2026-12-12):**
- x402 v1 supports Solana mainnet with USDC; the protocol, the 402 format,
  and the Solana `transferChecked` flow are real and used by live
  open-source services (x402-research, x402-activities).
- PayAI's facilitator publicly lists v1 `exact` on `solana` mainnet and
  answers `/health` with ok. Its fee payer is published
  (`CjNFTjvBhbJJd2B5ePPMHRLx1ELZpa8dwQgGL727eKww`, re-verified
  2026-12-12 ~13:00 CET).
- Coinbase's x402.org facilitator does **not** settle Solana mainnet on v1
  (only devnet) — a common trap; the PayAI facilitator must be used instead.
- The receiving address is a valid Solana pubkey; the USDC mint address is
  correct; the price math (6 decimals) is correct. The address IS funded
  (0.01095536 SOL, USDC token account with 1.959968 USDC) — see §4.
- The reference server's 402 path was tested locally (see §7).
- **Direct path, proven on mainnet 2026-12-12 ~12:08 CET:** the owner paid
  0.002 USDC to himself from Phantom (signature
  `2v4Xkz7ZNzC4BjjRW2Dx7XiU31YW7rotWU6VHMzEgKZf9FFiieWzBvd6gpWSgVsV94CGjPRrP8v6mRkKLdJSwqrC`,
  fee 79,939 lamports). The public endpoint called with
  `payment_signature=<that signature>` returned **HTTP 200, live BTC
  47,658 USD (+1.87%, CoinGecko), `amount_usdc` 0.002, `settled_tx` =
  the owner's signature, network `solana`.** The first attempt returned
  402 because the public Solana RPC was rate-limited (HTTP 429); the
  retry ~25 s later worked. That 429 is why the server now has multi-RPC
  fallback + retry (see §5).
- **Facilitator path, settle PROVEN on mainnet 2026-12-12 ~12:52 CET:**
  the owner funded the test buyer with 0.01 USDC; `buyer.py` paid
  twice via X-PAYMENT and the buyer balance fell 0.01 → 0.008 → 0.006,
  i.e. 0.002 USDC per query reached the owner. BUT both times the
  server answered HTTP 502 `{"error": "upstream price feed failed:
  HTTP Error 429: Too Many Requests"}` instead of 200 — CoinGecko was
  rate-limited and the server settled first, then failed to fetch the
  price. That bug is fixed in `server.py` (verify → fetch → settle,
  45 s price cache, Binance fallback, 503 instead of 502 when the feed
  is down; tested locally, see §7).
- **Facilitator path, 200-after-settle PROVEN on mainnet 2026-12-12
  ~13:01 CET:** after the fixed server was redeployed on Render,
  `buyer.py` paid via X-PAYMENT through the PayAI facilitator and got
  **HTTP 200, live BTC 47,640.19 $ (+1.47%, source Binance — the
  Binance fallback working while CoinGecko was down)**. Settlement
  verified on-chain the same day: settled_tx
  `3z6CdGs6CyVHFY8xrXYqBPzGYZizHmB5hLbYPCWPV6PLAtdRR2AZTg9CkLK2g8nRHw27rSR7bd1jHkeLJF39kuZ3`,
  no error, buyer 0.006 → 0.004 USDC, owner +0.002 USDC. The test
  buyer now holds 0.004 USDC (2 queries left) — do not waste them.
- **x402 v2, code done 2026-12-12 ~13:15 CET, not yet deployed:**
  dual-stack v1+v2 in `server.py` (see §3.5), tested locally (see §7).
  The v2 verify path reaches the live PayAI facilitator (bogus v2
  payloads return the facilitator's own `invalidReason`, not a shape
  error). A real funded v2 payment is still unproven — no v2 buyer
  client exists yet.

**Unproven / not yet done:**
- **No 200 response after a facilitator settlement on v2 has ever been
  seen.** (v1 200-after-settle is proven above.) A real v2 settlement
  needs a v2-capable buyer client; the reference x402 SDKs speak v2
  natively. Procedure once one exists: pay 0.002 USDC via the v2
  `PAYMENT-SIGNATURE` header and expect HTTP 200 with a live price.
- **Devnet end-to-end test is impossible without the owner:** devnet
  `requestAirdrop` is closed (410 on api.devnet.solana.com, 403 on
  publicnode devnet) and the Circle USDC faucet is a browser-only
  wallet flow (403 to scripts).
- Durable hosting: **done 2026-12-12** — live on Render (free plan),
  see §11. The localhost.run tunnel links are dead and superseded.
- **No listing exists anywhere.** x402scan and PayAPI Market were NOT
  submitted — see §12 for why (ephemeral URL; PayAPI also requires a
  Base x402 challenge, which this Solana-only service does not have).
- The live-price source (CoinGecko free API) is fine for a demo, but it is
  rate-limited and is not a licensed real-time market-data feed for stocks
  (stocks still need a real feed such as Finnhub).
- Facilitator trust: PayAI is a third-party service. It cannot steal funds
  it was not authorized to move, but if it goes down, settlement stops.
  The direct-verification fallback exists for that case, and it is the
  path already proven on mainnet.

## 7. Local test log (2026-12-12, no funds moved unless noted)

- `python3 server.py` starts on port 4021.
- `GET /v1/crypto/price?symbol=BTC` with no payment → HTTP 402, body lists
  the Solana USDC requirement, `payTo` = the owner's address, amount 2000.
- `GET` with a bogus `X-PAYMENT` header → facilitator returns invalid, server
  answers 402 again (no data served, no payment attempted).
- `GET /v1/crypto/price?symbol=XXX` → 400 unknown symbol (no price invented).
- Price fetch: live BTC price returned from CoinGecko public API.
- No transaction was signed, broadcast, or settled during testing.

### Hardened server, re-tested 2026-12-12 ~13:00 CET (pid 16617, port 4021)

- `GET /health` → 200; `GET /v1/crypto/price?symbol=BTC` → 402, correct terms.
- Bogus `payment_signature` → 402 `transaction not found` (multi-RPC
  fallback path exercised, no crash).
- The real mainnet test signature (already redeemed ~12:08 CET) →
  402 `signature already used` — persistent replay protection survives
  a restart (`settled.json`).
- Unknown symbol → 400. Bogus `X-PAYMENT` → 402 with the facilitator's
  own reason (`invalid_exact_svm_payload_transaction_could_not_be_decoded`).
- Public URL (see §11) re-verified from the internet after the restart:
  402 with correct terms, `/health` 200.

### Settle-then-fetch fix, tested locally 2026-12-12 ~13:30 CET (no funds moved)

`server.py` on port 4040 + a stubbed-payment test script (`/tmp/test_server_fix.py`,
7 checks, all passed):
- `/health` → 200; no payment → 402 with correct terms; unknown symbol → 400.
- `/openapi.json` → 200, valid JSON, paths: `/v1/crypto/price`, `/health`,
  `/openapi.json`, `/.well-known/x402`.
- `/.well-known/x402` → 200, valid JSON, `resource` + `payTo` (owner's
  address) + `asset` (USDC mint) + 1 `accepts` entry.
- Facilitator path, feed stubbed down → **503** "price feed unavailable —
  payment not taken", settle called **0** times. Feed up → 200, settle
  called exactly once.
- Direct path, feed stubbed down → **503**, record called **0** times.
  Feed up → 200, record called exactly once.
- Real Binance fallback (CoinGecko URL deliberately broken): live BTC
  47,719.31 $ from Binance, source `binance`.
- Cache: second `fetch_live_price("ETH")` within 45 s made 0 new HTTP calls.
- Real CoinGecko primary still works (BTC 47,687 $).

### TRACK A — three new paid endpoints, tested locally 2026-12-12 ~13:45 CET (no funds moved)

`server.py` on port 4044 + test script `/tmp/test_track_a.py`
(29 checks, all passed; the script is ephemeral, not in the repo):
- `/health` → 200, lists all four paid endpoints.
- Each new endpoint without payment → 402, v1 body Base first
  (`base`, `solana`, `maxAmountRequired: "2000"`, Base asset
  `...A02913`), `outputSchema` with `input` + `output` on both
  entries; `PAYMENT-REQUIRED` header decodes to v2
  (`x402Version: 2`, accepts `eip155:8453` then
  `solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp`, `amount: "2000"`),
  resource description matches the endpoint.
- Bogus v1 `X-PAYMENT` on stocks → 402; bogus v2
  `PAYMENT-SIGNATURE` on memecoin → 402; bogus v1 on fear-greed →
  402 (all reach the live PayAI facilitator at verify; no data
  served, no payment taken).
- Unknown stock symbol → 400 with the supported list
  (`AAPL, AMZN, META, MSFT, NVDA, QQQ, SPY, TSLA`); missing symbol
  → 400.
- `/openapi.json` → 200, all four paid paths + new schemas
  (`StockPriceResponse`, `MemecoinTopResponse`,
  `FearGreedResponse`); `/.well-known/x402` → 200, `resources` and
  `endpoints` list all four.
- Crypto regression: no payment → 402 (Base first), unknown symbol
  → 400. Unknown path → 404.
- Feeds verified live in-process (real data, no payment): all 8
  stock symbols return prices via Yahoo (AAPL 338.65, -0.81%,
  `market_open: false` — Saturday); top memecoin Dogecoin
  (0.04768 $, +1.03%, volume ~314.8M $); Fear & Greed 7,
  "Extreme Fear". Cache: second AAPL fetch within 45 s made no new
  HTTP call.
- Bug found and fixed during testing: the stock 24h change first
  used `meta.chartPreviousClose` (stale 345.87 → wrong -2.09%); it
  now uses the last two closes in the 5-day series (-0.81%,
  matching Yahoo's own percent). Stooq CSV times out from this VM
  (curl exit 28, twice) and is not used.
- `settled.json` unchanged by the tests.

### Buyer client, tested 2026-12-12 ~13:00 CET (no funds moved)

- `buyer.py --dry-run` → 402 parsed, canonical 3-instruction tx built
  (427 bytes) and partially signed; nothing sent.
- `buyer.py` (real run, unfunded test keypair) → the facilitator first
  rejected the 1-instruction tx with
  `invalid_exact_svm_payload_transaction_instructions_length`; after
  fixing the layout to the canonical ComputeLimit + ComputePrice +
  TransferChecked triple, the facilitator reached simulation and
  rejected with `transaction_simulation_failed` — the only remaining
  blocker is the buyer having no USDC. Local `simulateTransaction`
  confirms the cause (`InvalidAccountData` on the transfer: the buyer's
  USDC token account does not exist).

### x402 v2 dual-stack, tested locally 2026-12-12 ~13:15 CET (no funds moved)

`server.py` on port 4042, 25 checks, all passed (test script
`/tmp/test_v2.py` — ephemeral, not in the repo):
- No payment → 402, body v1 (`x402Version: 1`, 2 accepts) **and**
  `PAYMENT-REQUIRED` header decoding to v2 (`x402Version: 2`,
  `resource` object, 2 accepts: `solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp`
  and `eip155:8453`, `amount: "2000"` on both, `outputSchema` with
  `input` + `output` on both, `extensions.bazaar.discoverable: true`).
- Bogus v2 Solana `PAYMENT-SIGNATURE` (garbage transaction) → 402
  with the facilitator's own reason
  (`invalid_exact_svm_fee_payer_mismatch`) — proves the v2 verify
  request shape is accepted by PayAI: a shape error would come back
  as HTTP 400 / parse error, not a 402 `invalidReason`.
- Bogus v2 Base `PAYMENT-SIGNATURE` (zeroed EIP-3009 authorization)
  → 402 with `invalid_exact_evm_signature` — same proof for the
  Base v2 rail.
- v2 payload with an unknown network in `accepted` → 402
  "unsupported payment network". v2 object inside an `X-PAYMENT`
  header → routed as v2, 402 with the facilitator's reason.
- Bogus v1 `X-PAYMENT` → 402 (regression OK), still dual-stack.
  Used direct signature → 402 "signature already used". Unknown
  symbol → 400.
- `/health` → 200, `x402Versions: [1, 2]`; `/openapi.json` → 200,
  mentions v2; `/.well-known/x402` → 200, `x402Versions: [1, 2]`,
  `acceptsV2` (2 entries), `paymentRequiredV2.x402Version: 2`.
- `settled.json` unchanged by the bogus tests.
- Bug found and fixed during testing: the v2 router lowercased the
  network before matching, which broke every v2 Solana payment (the
  base58 genesis hash is case-sensitive). Fixed to exact match with a
  case-insensitive fallback; re-tested — the Solana v2 bogus payload
  then reached the facilitator.
- **Base asset address corrected during this task:** the address
  previously in the code (`...029029`) has **no contract code** on
  Base mainnet (verified live via `eth_getCode` → `0x`) — a Base
  payment to it could never settle, and it is the reason the PayAPI
  submission failed. The correct canonical USDC on Base is
  `0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913` (verified live:
  `name()` "USD Coin", `symbol()` "USDC", `decimals()` 6, contract
  code present). `server.py`, `SPEC.md` and `MEMORY.md` now carry
  only `...A02913`; no occurrence of `...029029` remains in
  `server.py`.

## 8. Smallest next step to the first real paid query

1. **Fund the receiving address once** (a few cents of SOL + a tiny USDC
   transfer from the owner's own wallet) so its USDC token account exists.
   **Done 2026-12-12** — the address holds 0.01095536 SOL and 1.959968 USDC.
2. **Deploy `server.py` on a public host with a domain + TLS** (any cheap
   VPS / Railway / Fly.io; no keys needed) and confirm from the open internet
   that `GET /v1/crypto/price?symbol=BTC` returns 402 with the Solana terms.
   **Done 2026-12-12** — live on Render (free plan, Oregon), stable URL
   `https://agentpay-x402-solana.onrender.com`, auto-deploys from the public
   GitHub repo `ciocan666-create/agentpay-x402-solana` (main branch).
   The localhost.run tunnel links are dead and superseded.
3. **Test end-to-end on devnet first** (`solana-devnet`, facilitator
   `x402.org`, devnet USDC from the Circle faucet): run a buyer script that
   pays $0.002 and receives the price. Cost: $0.
   **Blocked without the owner:** devnet airdrop is closed (410) and the
   Circle faucet is browser-only. The buyer client supports
   `--network devnet`, but no funded devnet wallet can be created
   programmatically.
4. **Then one real mainnet test**: the owner (or a test agent) pays $0.002
   in USDC on Solana mainnet via the PayAI facilitator and receives the live
   price. Check the USDC arrives in the wallet. Cost: $0.002 + a fraction of
   a cent of fees (paid by the facilitator's fee payer).
   **Direct path: DONE 2026-12-12 ~12:08 CET** (HTTP 200, BTC 47,658 $).
   **Facilitator path: DONE 2026-12-12 ~13:01 CET** — after the fixed server
   was redeployed on Render, `buyer.py` (test keypair funded by the owner
   with 0.01 USDC) paid via X-PAYMENT through the PayAI facilitator and got
   **HTTP 200, live BTC 47,640.19 $ (+1.47%, source Binance)**. Settlement
   verified on-chain the same day: settled_tx
   `3z6CdGs6CyVHFY8xrXYqBPzGYZizHmB5hLbYPCWPV6PLAtdRR2AZTg9CkLK2g8nRHw27rSR7bd1jHkeLJF39kuZ3`,
   no error, buyer 0.006 → 0.004 USDC, owner +0.002 USDC. (Two earlier
   facilitator payments on 12 Dec settled but returned 502 because the
   CoinGecko feed was rate-limited after settling — the bug the fixed server
   corrects by fetching the price before settling.)
5. **Only then list it**: submit the public URL to x402scan
   (`https://www.x402scan.com/resources/register`) and PayAPI Market
   (`https://payapi.market/list`), which both verify the endpoint answers 402.
   After the first settled mainnet payment, Agentic.Market / Bazaar indexes
   it automatically.
   **Not done — blocked, see §12.**

## 12. Listing status — x402scan LISTED, PayAPI LISTED (pending review) (2026-12-12 ~13:22 CET)

- **x402scan (`https://www.x402scan.com/resources/register`)** — first
  submission was **refused with "No discovery document found"**: the
  origin served 404 for `/openapi.json`, `/.well-known/x402` and
  `/.well-known/mpp`. The fix was deployed (both docs now served, verified
  live 200 on the Render URL). **Resubmission 2026-12-12 ~14:05 CET was
  refused again, for a NEW reason**: `success:false`,
  `error.type:"parseErrors"`, `parseErrors:["x402 v1 response detected —
  migrate to v2 spec"]`. The discovery-document check now passes, but
  x402scan requires **x402 v2** and the server only speaks v1. Two
  additional warnings were returned: `SCHEMA_INPUT_MISSING` and
  `SCHEMA_OUTPUT_MISSING` (the 402 `accepts` entry has no
  `outputSchema.input` / `outputSchema.output`), plus
  `X402_VERSION_V1_NOT_SUPPORTED` ("not supported by agentcash"). Listing
  on x402scan therefore needs a server upgrade to x402 v2 (new payload
  format, v2 facilitator calls, network IDs such as
  `solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp` for mainnet) plus
  input/output schemas in the 402 response. Submitting the bare origin
  URL instead returns `notInSpec` ("endpoint not listed in the origin's
  openapi.json") — the endpoint URL itself is the correct submission.
  **Update 2026-12-12 ~13:15 CET:** the v2 upgrade is done in
  `server.py` (code only, tested locally, not yet deployed — see §3.5
  and §7): dual-stack v1+v2, `PAYMENT-REQUIRED` header carrying the v2
  `PaymentRequired` object, input/output schemas on both v2 accepts
  entries. **LISTED 2026-12-12 ~13:19 CET:** after the v2 server was
  deployed on Render (commit 035598b, verified live: 402 with v1 body +
  v2 `PAYMENT-REQUIRED` header, input/output schemas present), the
  resubmission to x402scan's `public.resources.register` returned
  `success:true`. Resource ID `ea95e5ba-c4ba-4c47-9af0-ee58f9b13941`,
  origin ID `6e52751b-a127-4bc2-9caf-126dd8e89e2b`, x402Version 2, two
  accepts (Solana payTo `wSUN…`, Base payTo `0x5101…` with the corrected
  asset `…A02913`), discovery via openapi (4 resources found). Confirmed
  live afterwards with x402scan's own `public.resources.checkRegistered`:
  `registered: ["https://agentpay-x402-solana.onrender.com/v1/crypto/price"]`,
  `unregistered: []`. Two non-blocking warnings remain
  (`SCHEMA_INPUT_MISSING` / `SCHEMA_OUTPUT_MISSING` at
  `extensions.bazaar.schema.properties`, severity error) — registration
  succeeded despite them. Note: no static detail-page URL could be
  resolved (the site renders client-side; curl gets 404 on
  `/resources/<id>`); the listing is browsable at
  https://www.x402scan.com/all and the home page.
  entries. Remaining: push to GitHub → Render redeploy → verify the
  live 402 carries the v2 header → resubmit the endpoint URL.
- **PayAPI Market (`https://payapi.market/list`)** — its own page states:
  (a) a durable URL is required; "ephemeral hosts (trycloudflare, ngrok,
  sslip, random zrok shares)" and "sandbox and tunnel hosts are blocked";
  (b) the paid route must answer a **Base** x402 challenge — "a URL that
  does not already answer a Base x402 challenge is refused on the spot"
  and "extra.name must be 'USD Coin' on Base USDC". Our service has an
  ephemeral localhost.run URL **and** a Solana-only 402 (no Base 0x
  address exists), so a submission would be refused on both counts.
  Solana is only an optional extra box there ("your Base 402 still
  decides the submit"). Listing on PayAPI therefore needs, in order: a
  durable Render domain, then a Base rail (owner provides a 0x address
  and the 402 lists a second Base entry), then submission.
  **Update 2026-12-12 ~14:00 CET:** the durable Render domain exists
  AND the Base rail now exists in `server.py` (code only, tested
  locally, not yet deployed): the 402 answers a Base challenge with
  `payTo 0x5101fcdb7f9b13674b582a0ea622652783121873`, asset Base USDC,
  `extra.name` exactly `"USD Coin"`. Remaining for submission: push to
  GitHub → Render redeploy → verify the live 402 shows the Base entry →
  submit. A funded Base buyer test is still unproven (see §13).
  **Update 2026-12-12 ~13:15 CET — wrong Base USDC address found and
  fixed:** the asset address the code carried (`...029029`) has **no
  contract code** on Base mainnet (verified live, `eth_getCode` →
  `0x`) — a Base payment to it could never settle, and that is why
  the PayAPI submission failed. The correct canonical USDC on Base is
  `...A02913` (verified on-chain: name "USD Coin", symbol "USDC",
  decimals 6). The Base rail must be re-pushed with the corrected
  address before any PayAPI resubmission.
  **Update 2026-12-12 ~13:20 CET — corrected code deployed, resubmission
  refused for a NEW reason:** the live 402 now shows the Base entry
  with the correct asset `...A02913`, so the Base rail IS detected —
  but PayAPI answered HTTP 400, code `"solana_first"`: "Base is in
  this challenge, but it is not first. Put the Base accept first in
  accepts[] and resubmit." The 402 listed Solana first, Base second.
  **Fix (code only, tested locally, not yet deployed):** `server.py`
  `payment_requirements_all()` and `payment_requirements_v2_all()` now
  return Base first, Solana second; local test on port 4043 confirms
  v1 order `['base', 'solana']`, v2 header order
  `['eip155:8453', 'solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp']`,
  `/.well-known/x402` order `['base', 'solana']`, health 200. The
  order is presentation only — payment routing picks the entry matching
  `paymentPayload.network`.
  **Update 2026-12-12 ~13:22 CET — LISTED (pending review):** the reordered
  code was pushed (commit 78d344b) and redeployed on Render (Live 13:21
  CET); live 402 verified accepts[0]=base (asset `...A02913`,
  extra.name "USD Coin"), accepts[1]=solana. Resubmission via
  `POST /api/agent/submit-listing` returned HTTP 200, `ok: true`,
  **listing ID `a0fa1f97-6254-4da8-9c9d-65ad4940fd88`, status
  `pending_review`**, name "Live crypto price in USD - AgentPay
  Markets", category Finance, network base, price 0.002 USDC, provider
  ID `b36cec29-da60-4ebd-ad04-a87590812e66`. Triage auto-passed and a
  confirmation email was sent to ciocan666@gmail.com. Next: PayAPI will
  test the API with a real paid call (up to $0.10 USDC on Base); if it
  succeeds, the listing gets a settlement-verified badge and appears in
  the marketplace. Caveat from triage (info level): "No Solana payout
  address is on record for this provider, so the Solana rail is shown
  but cannot be tested yet" — PayAPI recorded only the Base payTo.
- **Agentic.Market / Bazaar** — indexes automatically after the first
  settled mainnet payment through a facilitator. That requires the
  facilitator-path test (step 4 above) to pass first. See §3.4 for how
  Bazaar cataloging actually works — and its limit: the Coinbase Bazaar
  only indexes payments settled through the CDP facilitator, which
  settles neither Solana mainnet nor Base mainnet today, so Coinbase
  Bazaar indexing is not achievable right now; PayAI's catalog is the
  realistic one (PayAI lists `bazaar` in its `/supported` extensions).
- **TRACK C discovery sweep (2026-12-12 ~13:30 CET, full record in
  `DISCOVERY.md`) — 3 new listings, 1 pending, 1 blocked:** 402 Index:
  registered, pending review, service ID
  `4b66d48b-0b34-4595-8197-8aeb0ced8e8c` (its live probe verified the v2
  402 on both rails). Agent402: `listed: true`, `routable: true`,
  `health: 1`, 1 tool. x402dash: registered, `verified: true`
  (endpoint ID `agentpay-x402-solana.onrender.com/v1/crypto/price?symbol=BTC`).
  Rooms by Aurmada: listing created, slug `agentpay-markets`, status
  `pending` staff review — its auto-check misread the service as an MCP
  server (trust 15/100); page
  https://rooms.aurmada.com/agents/agentpay-markets. YourAITools:
  auto-REJECTED — its probe hits the bare path `/v1/crypto/price` and
  gets 400 (no `?symbol=`), not 402; resubmission is impossible until
  the server answers 402 before validating the symbol (see §13 row 9).
  Not submitted: x402-trust.com (JS form, needs a browser agent),
  awesome-x402 lists (needs a GitHub PR in the user's name), PayAI
  catalog / Agentic.Market / autonomo.fun / x402-list (automatic from
  settlements — no action). Not applicable: MCP directories (no MCP
  server exists). Skipped as paid: Ontario Protocol, RapidAPI,
  x402.direct search. $0 spent, no accounts created, no keys used.

## 13. What remains for 100% — with who must do each

| # | Remaining item | Who | Status |
|---|---|---|---|
| 1 | Durable hosting: free Render account (once, in the browser), deploy `server.py` there, stable domain + TLS | Owner (creates the account); Muse deploys | **Done 2026-12-12** — live at `https://agentpay-x402-solana.onrender.com` |
| 2 | Funded mainnet buyer run: a buyer keypair with ≥ 0.002 USDC pays via `buyer.py` and gets HTTP 200 (facilitator path) | Owner (funds the test keypair from his own wallet; Muse runs the client) | **Done 2026-12-12 ~13:01 CET** — HTTP 200, live BTC 47,640.19 $ via the Binance fallback, settled_tx `3z6CdGs6CyVHFY8xrXYqBPzGYZizHmB5hLbYPCWPV6PLAtdRR2AZTg9CkLK2g8nRHw27rSR7bd1jHkeLJF39kuZ3` (verified on-chain: buyer 0.006 → 0.004 USDC, owner +0.002). Buyer has 0.004 USDC left (2 queries) — do not waste them. |
| 2b | Funded mainnet buyer run (Base): a Base buyer wallet with ≥ 0.002 USDC (+ a little ETH for safety) pays via an EIP-3009 x402 client and gets HTTP 200 | Owner (funds a Base test wallet from his own wallet; Muse runs the client) | **Not started — no funded Base buyer exists.** The server side is done in code (not yet deployed). The facilitator pays the settlement gas, so the buyer needs no ETH to pay — a small ETH balance is only a safety net. No Base buyer client script exists yet (`buyer.py` is Solana-only). |
| 3 | List on x402scan after (1) | Muse | **DONE 2026-12-12 ~13:19 CET — LISTED.** After the v2 server was deployed on Render (commit 035598b), resubmission returned `success:true`: resource ID `ea95e5ba-c4ba-4c47-9af0-ee58f9b13941`, origin ID `6e52751b-a127-4bc2-9caf-126dd8e89e2b`, x402Version 2, two accepts (Solana + Base with the corrected asset `…A02913`). Confirmed live via x402scan's own `checkRegistered`: resource in `registered`, `unregistered: []`. Two non-blocking bazaar-schema warnings remain. Browse at https://www.x402scan.com/all. |
| 3b | Funded v2 buyer run: a v2-capable buyer pays 0.002 USDC via `PAYMENT-SIGNATURE` (either rail) and gets HTTP 200 | Muse (builds/adapts a v2 buyer client); owner funds it if a new test wallet is needed | **Not started — no v2 buyer client exists yet** (`buyer.py` is v1-only). The v2 verify path is proven to reach the live PayAI facilitator (bogus v2 payloads return its own `invalidReason`, §7); a real v2 settlement is unproven. The reference x402 SDKs speak v2 natively. |
| 4 | List on PayAPI Market after (1) + a Base rail (owner's 0x address) | Owner (0x address); Muse submits | **DONE 2026-12-12 ~13:22 CET — LISTED, status `pending_review`.** Base rail done (address `0x5101fcdb7f9b13674b582a0ea622652783121873`, `extra.name` exactly `"USD Coin"`); the Base USDC asset address was WRONG (`...029029`, no contract on Base) and corrected to the canonical `...A02913` (verified on-chain); the `solana_first` refusal (Base must be accepts[0]) was fixed by reordering Base first, deployed (commit 78d344b, Render Live 13:21 CET). Resubmission returned HTTP 200, listing ID `a0fa1f97-6254-4da8-9c9d-65ad4940fd88`, provider ID `b36cec29-da60-4ebd-ad04-a87590812e66`, triage auto-passed. Next: PayAPI tests the API with a real paid call (up to $0.10 USDC on Base); if it succeeds, the listing gets a settlement-verified badge and appears in the marketplace. Caveat: triage notes no Solana payout address is on record, so the Solana rail is shown but cannot be tested by PayAPI yet. |
| 4b | Bazaar indexing (PayAI catalog) after the first settled payment carrying the bazaar extension | Automatic, once a payment settles | **Not started** — needs a settled payment through PayAI with the extension echoed (see §3.4). Coinbase Bazaar is **not achievable now** (CDP facilitator settles no mainnet rail). |
| 5 | First real agent buyer (organic discovery) | Market — cannot be forced | After (2)+(3) |
| 6 | **New endpoints (TRACK A, 2026-12-12): push `server.py` + `SPEC.md` to GitHub → Render redeploy → verify live 402s on `/v1/stocks/price`, `/v1/memecoin/top`, `/v1/market/fear-greed` (Base first, correct schemas)** | Muse (push); Render auto-deploys | **Code done + tested locally (29/29 checks, §7, §14); NOT pushed, NOT deployed.** |
| 7 | Re-submit / refresh the x402scan + PayAPI Market listings so the three new endpoints are discoverable (x402scan lists only the crypto resource today; PayAPI lists only the crypto endpoint, pending_review) | Muse | **Not started — blocked on (6).** A funded paid query on a new endpoint (0.002 USDC) is also still unproven. |
| 8 | TRACK C discovery sweep (2026-12-12 ~13:30 CET): 402 Index, Agent402, x402dash, Rooms, YourAITools | Muse | **Done — 3 listed, 1 pending, 1 blocked.** 402 Index registered pending review (`4b66d48b-0b34-4595-8197-8aeb0ced8e8c`); Agent402 listed + routable, health 1; x402dash registered, verified true; Rooms listing created, pending staff review (auto-check misread it as MCP). YourAITools auto-rejected — see (9). Full record: `DISCOVERY.md`. $0 spent, no accounts, no keys. |
| 9 | Server fix: `GET /v1/crypto/price` with no `?symbol=` must return 402, not 400 (directory probes hit the bare path) | Muse (code); needs deploy | **Not done.** Blocks the YourAITools re-submission (their manifest path forbids `?`, so the probe always hits the bare path). Fix: answer the 402 challenge before validating the symbol, or default a missing symbol to BTC. Then re-submit to YourAITools free API. |

Nothing above needs the owner's seed phrase or private key, and no step
spends the owner's money except the 0.002 USDC test payment in (2),
which lands in his own receiving address.

## 14. New paid endpoints — TRACK A (2026-12-12, code only, NOT yet deployed)

Three new paid endpoints added to `server.py`, all **$0.002 USDC per
query (2,000 base units)**, same dual-stack v1+v2 402 (Base first,
Solana second), same verify → fetch → settle order (a failed feed
returns 503 and takes no payment), same 45 s cache pattern with a
separate cache key per endpoint. Tested locally (port 4044, 29 checks,
all passed — see §7); **not pushed to GitHub, not on Render yet**.

| Endpoint | Source (verified live 2026-12-12 from this VM) | Returns |
|---|---|---|
| `GET /v1/stocks/price?symbol=AAPL` | Yahoo Finance chart API (`query1`/`query2.finance.yahoo.com/v8/finance/chart/<SYM>?range=5d&interval=1d`), no key. **Stooq CSV was tried first and times out from this VM (curl exit 28, twice) — NOT used.** | `symbol`, `price_usd`, `change_24h_pct`, `market_open` (bool), `as_of` (regularMarketTime), `source: "yahoo"`, `fetched_at`, `payment` |
| `GET /v1/memecoin/top` | CoinGecko `coins/markets?category=meme-token&order=volume_desc&per_page=1` (no key) | `name`, `symbol`, `price_usd`, `change_24h_pct`, `volume_24h_usd`, `source: "coingecko"`, `fetched_at`, `payment` |
| `GET /v1/market/fear-greed` | `https://api.alternative.me/fng/?limit=1` (no key) | `value` (0-100), `label` (e.g. `"Extreme Fear"`), `timestamp`, `source: "alternative.me"`, `fetched_at`, `payment` |

Stocks details:
- Supported symbols (minimum): `SPY, QQQ, AAPL, NVDA, TSLA, MSFT,
  AMZN, META`. Unknown symbol → 400 with the supported list (same as
  crypto) — never an invented price.
- Outside US market hours the price returned is the **last close** and
  `market_open` is `false` (computed from
  `currentTradingPeriod.regular` start/end vs now); the response says
  so via `market_open` + `as_of`. Live check 2026-12-12 ~13:45 CET
  (Saturday, market closed): AAPL 338.65 $, `market_open: false`,
  `as_of` = Fri 2026-12-11 21:00 UTC (16:00 EST close).
- 24h change is computed from the last two closes in the returned
  5-day series (AAPL Fri 338.65 vs Thu 341.43 = **-0.81%**, matching
  Yahoo's own `regularMarketChangePercent`). **Bug found and fixed
  during testing:** `meta.chartPreviousClose` (345.87) is stale — it
  matches no close in the window — and gave a wrong -2.09%. It is
  only a last-resort fallback now (after Yahoo's own percent).
- All 8 symbols verified live returning real prices (AAPL 338.65,
  SPY 705.29, QQQ 640.57, NVDA 127.53, TSLA 349.17, MSFT 439.91,
  AMZN 252.39, META 687.34 — all `market_open: false`, Saturday).

Memecoin / Fear & Greed details:
- Live check 2026-12-12: top memecoin = **Dogecoin** (DOGE,
  0.04768 $, +1.03%, volume ~314.8M $); Fear & Greed = **7,
  "Extreme Fear"**.
- No parameters; no symbol validation needed.

Discovery: all three are listed in `/openapi.json` (paths + new
schemas `StockPriceResponse`, `MemecoinTopResponse`,
`FearGreedResponse`, version bumped to 0.4.0) and in
`/.well-known/x402` (`resources` + `endpoints` arrays, each with its
own `accepts`/`acceptsV2`/`paymentRequiredV2`, Base first). Each
endpoint's 402 carries its own description and input/output schemas
(v1 body + v2 `PAYMENT-REQUIRED` header). `/health` lists all four
paid endpoints. The shared paid flow was refactored into
`Handler._handle_paid()` — the crypto endpoint uses the same code
path as before (regression-tested: 402 without payment, 400 unknown
symbol, bogus v1/v2 payments → 402).

**Proven (local, no funds moved):** all three feeds return real live
data; 402 terms + schemas correct on all three (v1 Base first, v2
header decodes, amount "2000"); bogus v1/v2 payments → 402; unknown
stock symbol → 400; discovery docs list all four endpoints; crypto
regression OK; `settled.json` unchanged by the tests.
**Bare-path 402 fix (coordinator, 2026-12-12, code only, NOT yet
deployed):** `GET /v1/crypto/price` and `/v1/stocks/price` with no
`?symbol=` used to answer 400, which made YourAITools auto-reject the
listing (its probe hits the bare path and expects a 402). A missing
symbol now defaults to BTC (crypto) / SPY (stocks) and returns the
402 for that resource; a symbol that IS given but unknown still gets
400. Tested locally (port 4045): bare crypto → 402
(`?symbol=BTC`, Base first), bare stocks → 402 (`?symbol=SPY`),
unknown symbol → 400, memecoin/fear-greed → 402, health/openapi/
well-known → 200. After deploy, re-submit to YourAITools (free API;
first submission `sub_6j55tmhwuw` was rejected and is dead — a fresh
submission is needed; see DISCOVERY.md).
**Unproven:** a real funded paid query on any new endpoint (needs a
buyer with 0.002 USDC, same as the crypto test in §8 step 4); the
new endpoints are not listed anywhere yet — x402scan already lists
only the crypto resource, PayAPI lists only the crypto endpoint
(pending_review). After deploy, re-submit / refresh both listings so
the new endpoints are discoverable (see §13 rows 6–7).

## 9. Fallbacks if Solana x402 does not work out

- **Direct USDC transfer + signature verification** (`--direct` mode in
  `server.py`): the buyer sends USDC straight to the address, then calls the
  endpoint with the transaction signature; the server verifies it on-chain.
  No facilitator needed, but the buyer must pay their own SOL fee and the
  UX is worse (two steps, no standard client libraries). Solana only.
- **Base (EVM) rail: DONE in code 2026-12-12** (see §1, §3.1, §3.2b): the
  endpoint lists a second 402 entry (USDC on Base, EIP-3009) settled by
  the PayAI facilitator. It doubles the buyer pool (most x402 buyers
  today hold USDC on Base) and unblocks the PayAPI Market listing (see
  §12). Not yet deployed — needs a push to GitHub + a funded Base buyer
  test.
- **API-key subscription as a stopgap**: sell monthly access for fiat/crypto
  manually until the x402 flow is proven. Slower, but it works today.

## 10. Sources (checked 2026-12-12)

- PayAI facilitator `/supported` + `/health` — `https://facilitator.payai.network`
  (v1 `exact` on `solana`, fee payer `CjNFTjvBhbJJd2B5ePPMHRLx1ELZpa8dwQgGL727eKww`)
- Coinbase x402 facilitator `/supported` — `https://x402.org/facilitator`
  (v1: `base-sepolia`, `solana-devnet` only)
- Consensus facilitator docs — `https://docs.consensus.canister.software/facilitator/overview/`
- Meridian Solana program docs — `https://docs.mrdn.finance/payments/solana-program`
- x402-research (Solana + Base, open source) — `https://github.com/nirholas/x402-research`
- x402-activities (Solana + Base, open source) — `https://github.com/nirholas/x402-activities`
- Crypto APIs x402 guide — `https://cryptoapis.io/blog/658-how-to-charge-ai-agents-for-your-api-with-x402`
- Solana mainnet RPC (`getBalance`, `getTokenAccountsByOwner`) — `https://api.mainnet-beta.solana.com`
- USDC mint on Solana mainnet: `EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v`

## 11. Deployment status, 2026-12-12 (see E2E-TEST-LOG.md for detail)

- Local server works and passed a local end-to-end test (direct path,
  mock RPC): paid query returns live price; replay / stale / too-small /
  unknown payments all correctly return 402.
- **Public URL live since 12 Dec 2026, 11:58 CET** — free localhost.run
  SSH tunnel (`ssh -R 80:127.0.0.1:4021 nokey@localhost.run`, tunnel ssh
  pid 15195). The domain has already rotated twice the same day:
  `7542dd82327110.app.lhr.life` → `a0b2d208e84d26.app.lhr.life` →
  `https://agentpay-x402-solana.onrender.com` (verified from the
  open internet 12 Dec 2026 ~13:00 CET: `GET /v1/crypto/price?symbol=BTC`
  returns HTTP 402 with `payTo` = the owner's address, network `solana`,
  `maxAmountRequired` 2000, USDC mint; `/health` returns 200).
  **Update 12 Dec 2026 12:25 CET: the runtime restarted, the tunnel and
  server died, and the public URL now returns 404. The local server was
  restarted (port 4021, health 200, no-payment 402 verified), but the
  SSH tunnel could NOT be reopened from background work — the connection
  is reset by the egress proxy. The public endpoint is down until the
  tunnel is restarted from the main chat or the server is deployed on
  Render (durable option). **Update 12:25 CET, same day: Render-ready
  prep done — `server.py` now binds `0.0.0.0` and reads `$PORT`,
  `render.yaml` (free plan, `python server.py --host 0.0.0.0 --port $PORT`,
  health check `/health`) and `RENDER-DEPLOY.md` (Romanian steps) added;
  retested locally: `/health` 200, `/v1/crypto/price?symbol=BTC` 402 with
  correct terms. Only remaining step for a stable public URL is the owner
  creating the free Render account.**
  Cloudflare quick tunnel does NOT work from this VM: Cloudflare itself
  returns 403 on provisioning (verified: the 403 carries
  `server: cloudflare` + cf-ray, i.e. it is Cloudflare refusing the
  shared egress IP, not the VM). The user enabled the direct-network-
  protocol toggles in Muse settings, which unblocked direct TCP (SSH to
  localhost.run, bore.pub:7835). Caveats: the localhost.run domain is
  free-tier, rotates, and is throttled when busy (requests slowed by
  seconds); for a durable deploy the owner should still create a free
  Render account.
- **Server hardened and restarted 12 Dec 2026 ~13:00 CET** (pid 16617,
  port 4021): multi-RPC fallback (`api.mainnet-beta.solana.com` +
  `solana-rpc.publicnode.com`, both verified live) with retry + backoff
  on 429/5xx/timeouts/truncated reads; persistent replay protection in
  `settled.json` (seeded with the real mainnet test signature).
  Re-verified after restart, locally and publicly: 402 + health 200,
  bogus signature → 402 `transaction not found`, redeemed signature →
  402 `signature already used`, unknown symbol → 400, bogus X-PAYMENT →
  402 with the facilitator's reason.
- Devnet end-to-end test could not run: devnet RPC airdrop is closed
  (410) and the Circle USDC faucet is a browser-only wallet flow.
- Real mainnet test procedure for the owner (he pays 0.002 USDC to
  himself from Phantom): `MAINNET-TEST.md`. **Direct path already
  proven 12 Dec 2026 ~12:08 CET** (HTTP 200, BTC 47,658 $). The
  facilitator-path buyer test procedure is in `BUYER-TEST.md`; it
  needs a buyer keypair holding ≥ 0.002 USDC on mainnet.
- **Update 12 Dec 2026 ~13:15 CET — Render is LIVE (durable):**
  `https://agentpay-x402-solana.onrender.com` (Render free plan, Oregon,
  auto-deploys from `https://github.com/ciocan666-create/agentpay-x402-solana`,
  main branch). Verified from the open internet: `/health` 200,
  `/v1/crypto/price?symbol=BTC` → 402 with correct terms. The
  localhost.run tunnel links are dead and superseded.
- **Update 12 Dec 2026 ~13:15 CET — facilitator settle proven, server
  502 bug found:** the owner funded the test buyer with 0.01 USDC;
  `buyer.py` paid twice via X-PAYMENT and the buyer balance fell
  0.01 → 0.008 → 0.006 (0.002 USDC per query reached the owner), but
  the server answered 502 both times (CoinGecko HTTP 429 — the server
  settled first, then failed to fetch the price).
- **Update 12 Dec 2026 ~13:30 CET — bug fixed locally, NOT yet
  deployed:** `server.py` now does verify → fetch → settle, 45 s price
  cache, Binance fallback, 503 instead of 502 when the feed is down,
  plus `/openapi.json` and `/.well-known/x402`. Tested locally (see §7).
  Needs: push `server.py` to GitHub (Render redeploys automatically) +
  one fresh facilitator test (buyer has 0.006 USDC left) + resubmit to
  x402scan.
- **Update 12 Dec 2026 ~14:00 CET — Base rail + Bazaar metadata added
  in `server.py`, code only, NOT yet deployed:** the 402 now offers
  Solana USDC and Base USDC (same $0.002), both settled by PayAI;
  each accepts entry carries Bazaar discovery info in `outputSchema`
  (v1 format); `/.well-known/x402` publishes both rails + service
  metadata. Tested locally (port 4041): 402 with both entries, bogus
  Base X-PAYMENT → 402 `invalid_exact_evm_signature` (proves the Base
  rail reaches the live PayAI facilitator). Needs: push to GitHub →
  Render redeploy → verify the live 402 shows both entries → a funded
  Base buyer test → resubmit to x402scan (which now refuses v1 anyway,
  see §12) and PayAPI Market.
