# AgentPay Markets — x402 payment layer on Solana (USDC)

Date: 2026-12-12. Status: live on Render (durable URL, see §11),
**not listed** anywhere; direct path proven on mainnet with a real
0.002 USDC payment; facilitator path SETTLES correctly (two real
payments reached the owner) but the server answered 502 because the
CoinGecko feed was rate-limited — fixed 2026-12-12 (fetch-before-settle
+ price cache + Binance fallback + discovery docs); needs a redeploy
and one fresh facilitator test.
All facts about facilitators below were checked live on 2026-12-12 (their public
`/supported` and `/health` endpoints). Prices and addresses are the project's own.

## 1. What we are selling

Live market data to AI agents, per query, paid in **USDC on Solana**:

| Endpoint | Price (USDC) | Price (base units, 6 decimals) |
|---|---|---|
| `GET /v1/crypto/price?symbol=BTC` | $0.002 | 2,000 |
| `GET /v1/crypto/price?symbol=ETH` | $0.002 | 2,000 |
| `GET /v1/stocks/quote?symbol=SPY` | $0.005 | 5,000 |
| `GET /v1/memecoins/top` | $0.010 | 10,000 |
| `GET /v1/market/fear-greed` | $0.002 | 2,000 |
| `GET /v1/market/overview` | $0.020 | 20,000 |

Receiving wallet (public address, given by the owner on 2026-12-12):

```
wSUN3w2Jj4daKDtejoS9Xj5z81HeoWZznJvEFeJhkVu
```

USDC mint on Solana mainnet: `EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v` (6 decimals).

## 2. Does x402 support Solana? Yes — but not through Coinbase's facilitator

The x402 protocol (v1, scheme `exact`) supports Solana natively. On Solana the buyer
does **not** sign an EIP-3009 authorization like on EVM. Instead the buyer signs an
SPL `transferChecked` transaction moving USDC from their token account to `payTo`,
and the facilitator's fee payer pays the SOL transaction fee, so the buyer needs
USDC only, no SOL. The facilitator verifies the signed payload and settles it
on-chain, then the server serves the data.

### Facilitators — checked live 2026-12-12

| Facilitator | URL | Solana mainnet (`solana`, v1 `exact`) | Verdict |
|---|---|---|---|
| **PayAI** | `https://facilitator.payai.network` | **Yes.** `/supported` lists v1 `exact` on `solana`, fee payer `CjNFTjvBhbJJd2B5ePPMHRLx1ELZpa8dwQgGL727eKww`. `/health` returns `{"status":"ok"}`. | **Use this one.** Also runs the PayAPI Market / Bazaar catalog, so a working endpoint can be listed there. |
| **Coinbase CDP / x402.org** | `https://x402.org/facilitator` | **No, for v1 mainnet.** `/supported` lists v1 `exact` only on `base-sepolia` and `solana-devnet`. (v2 lists Solana mainnet as `solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1`, but v2 is a different protocol version.) | Do **not** use for Solana mainnet v1. Use it only to test on `solana-devnet`. |
| **Consensus** | `https://facilitator.canister.software` | Yes — v2 `exact` on `solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp` (mainnet) and `solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1` (devnet), fee payer `J6EHzeiWxrffitfscuaZty9A9AKQVPte7G9VEoHubuGw`. | Backup option (v2 only). |
| **Meridian** | on-chain program `Ro6hz1smrm5zDh73849eDqKna9dE1EkPsWekAB5rBWm` | Live on mainnet-beta, settles USDC via `transfer_with_authorization`. | A Solana-native program, not a hosted facilitator API. More work, no hosted verify/settle REST. Not needed while PayAI works. |
| **tiny.place** | `https://api.tiny.place` | Settles on Solana in SOL or USDC, with its own signed-authorization format. | A marketplace facilitator, not a generic x402 facilitator for our own endpoints. Not used. |

**Conclusion: the standard, working path is x402 v1 + PayAI facilitator + Solana
mainnet.** No account, no API key, no private key is needed on the server side.
The server never holds a wallet and never pays gas.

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
      }
    }
  ]
}
```

Notes:
- `network` is the string `solana` (mainnet) in v1. In v2 it is
  `solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp`.
- `extra.feePayer` is the PayAI sponsor that pays the SOL fee, taken from
  PayAI's live `/supported` response. It must be re-read from `/supported`
  at deploy time, not hard-coded forever — the facilitator can rotate it.
- `maxTimeoutSeconds: 60` — the signed payment is only valid for 60 seconds.
- One 402 lists one rail here (Solana only). A second entry could offer Base
  (EVM, `payTo` = a 0x address) if the owner ever adds one. Today there is no
  Base address, so there is no Base rail.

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
  - returns HTTP 402 with the Solana USDC payment requirements when no
    `X-PAYMENT` header is present,
  - verifies + settles the payment through the PayAI facilitator, then
    returns the live price JSON,
  - supports `--direct` mode: verifies a submitted transaction signature
    directly against the public Solana RPC instead of the facilitator.
  - Run: `python3 server.py` (port 4021). Test: `curl localhost:4021/v1/crypto/price?symbol=BTC`
    → expect HTTP 402.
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
- **Facilitator path, settle PROVEN on mainnet 2026-12-12 ~13:15 CET:**
  the owner funded the test buyer with 0.01 USDC; `buyer.py` paid
  twice via X-PAYMENT and the buyer balance fell 0.01 → 0.008 → 0.006,
  i.e. 0.002 USDC per query reached the owner. BUT both times the
  server answered HTTP 502 `{"error": "upstream price feed failed:
  HTTP Error 429: Too Many Requests"}` instead of 200 — CoinGecko was
  rate-limited and the server settled first, then failed to fetch the
  price. That bug is fixed in `server.py` (verify → fetch → settle,
  45 s price cache, Binance fallback, 503 instead of 502 when the feed
  is down; tested locally, see §7). A fresh facilitator test after the
  redeploy is still needed to prove the 200. The buyer has 0.006 USDC
  left (3 queries) — do not waste them on tests before the redeploy.

**Unproven / not yet done:**
- **No 200 response after a facilitator settlement has ever been
  seen.** Settle itself is proven (two real payments, §6 above); the
  server's 200-after-settle is pending the redeploy of the fixed
  `server.py` + one fresh `buyer.py` run. Procedure: `BUYER-TEST.md`.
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
   **Facilitator path: pending** — procedure in `BUYER-TEST.md`; needs a
   buyer keypair holding ≥ 0.002 USDC on mainnet.
5. **Only then list it**: submit the public URL to x402scan
   (`https://www.x402scan.com/resources/register`) and PayAPI Market
   (`https://payapi.market/list`), which both verify the endpoint answers 402.
   After the first settled mainnet payment, Agentic.Market / Bazaar indexes
   it automatically.
   **Not done — blocked, see §12.**

## 12. Listing status — x402scan REFUSED, PayAPI still blocked (2026-12-12 ~13:15 CET)

- **x402scan (`https://www.x402scan.com/resources/register`)** — the
  submission was **refused with "No discovery document found"**: the
  origin served 404 for `/openapi.json`, `/.well-known/x402` and
  `/.well-known/mpp`. The fix is in `server.py` now (both
  `/openapi.json` and `/.well-known/x402` are served, tested locally
  2026-12-12 ~13:30 CET) — it needs a push to GitHub (Render redeploys
  automatically) and then a resubmission of the Render URL.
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
  **Update:** the durable Render domain now exists; the Base rail is
  still missing.
- **Agentic.Market / Bazaar** — indexes automatically after the first
  settled mainnet payment through a facilitator. That requires the
  facilitator-path test (step 4 above) to pass first.

## 13. What remains for 100% — with who must do each

| # | Remaining item | Who | Status |
|---|---|---|---|
| 1 | Durable hosting: free Render account (once, in the browser), deploy `server.py` there, stable domain + TLS | Owner (creates the account); Muse deploys | **Done 2026-12-12** — live at `https://agentpay-x402-solana.onrender.com` |
| 2 | Funded mainnet buyer run: a buyer keypair with ≥ 0.002 USDC pays via `buyer.py` and gets HTTP 200 (facilitator path) | Owner (funds the test keypair from his own wallet; Muse runs the client) | **Settle proven** (2 payments, buyer 0.01 → 0.006 USDC); **200-after-settle pending** redeploy of the fixed server + one fresh run (buyer has 0.006 USDC left = 3 queries) |
| 3 | List on x402scan after (1) | Muse | **Resubmit after redeploy** — was refused ("No discovery document found"); discovery docs now in `server.py` |
| 4 | List on PayAPI Market after (1) + a Base rail (owner's 0x address) | Owner (0x address); Muse submits | Blocked by no Base address (durable URL now exists) |
| 5 | First real agent buyer (organic discovery) | Market — cannot be forced | After (2)+(3) |

Nothing above needs the owner's seed phrase or private key, and no step
spends the owner's money except the 0.002 USDC test payment in (2),
which lands in his own receiving address.

## 9. Fallbacks if Solana x402 does not work out

- **Direct USDC transfer + signature verification** (`--direct` mode in
  `server.py`): the buyer sends USDC straight to the address, then calls the
  endpoint with the transaction signature; the server verifies it on-chain.
  No facilitator needed, but the buyer must pay their own SOL fee and the
  UX is worse (two steps, no standard client libraries).
- **Add a Base (EVM) rail**: if the owner provides a 0x address, the same
  endpoint can list a second 402 entry (USDC on Base, EIP-3009) settled by
  the Coinbase facilitator. That doubles the buyer pool (most x402 buyers
  today hold USDC on Base).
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
