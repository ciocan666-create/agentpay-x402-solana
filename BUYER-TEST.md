# Testul cumpărătorului x402 (calea prin facilitator) — procedură

**Scop:** să dovedească un capăt la altul că un agent real poate plăti
0,002 USDC prin facilitatorul PayAI și primește prețul live (HTTP 200 cu
`X-PAYMENT-RESPONSE`). Calea directă (`payment_signature`) e deja dovedită
pe mainnet pe 12 dec 2026 (~12:08 CET, BTC 47.658 $). Asta testează cealaltă
cale: antetul `X-PAYMENT` cu tranzacția parțial semnată.

## Stadiu la 12 dec 2026, ~13:30 CET

- **Facilitatorul DECONTEAZĂ — dovedit pe mainnet ~13:15 CET:** proprietarul
  a alimentat portofelul de test cu 0,01 USDC; `buyer.py` a plătit de două
  ori prin X-PAYMENT și soldul cumpărătorului a scăzut 0,01 → 0,008 →
  0,006, adică 0,002 USDC per interogare au ajuns la proprietar. **Dar
  serverul a răspuns 502 de ambele ori** (`upstream price feed failed:
  HTTP Error 429`) în loc de 200 — CoinGecko era suprasolicitat și
  serverul deconta mai întâi, apoi nu mai putea aduce prețul.
- **Bug reparat ~13:30 CET, local, NEDEPLOYAT încă:** `server.py` face
  acum verify → fetch preț → settle; dacă feedul pică, răspunde 503
  fără să ia plata (niciodată 502 după decontare); prețurile sunt în
  cache 45 s; CoinGecko are fallback pe Binance. Testat local (vezi
  `SPEC.md` §7). **Nu consuma cele 0,006 USDC rămase (3 interogări)
  pe teste înainte de redeploy** — mai întâi push pe GitHub (Render
  redeployează automat), apoi un test proaspăt cu `buyer.py`.
- Dovedit fără fonduri: clientul citește 402, construiește tranzacția
  canonică x402 SVM cu 3 instrucțiuni (SetComputeUnitLimit 8000,
  SetComputeUnitPrice 1, TransferChecked 2000 unități USDC), o semnează
  parțial (semnătura cumpărătorului prezentă, slotul fee payer gol pentru
  facilitator), o trimite cu `X-PAYMENT`, iar facilitatorul PayAI o
  primește și ajunge la simulare — respinge cu
  `transaction_simulation_failed`, pentru că portofelul de test nu are
  cont USDC și nu are fonduri. Simularea locală confirmă cauza:
  `InstructionError [2, "InvalidAccountData"]` la TransferChecked
  (contul-sursă USDC al cumpărătorului nu există pe chain).
- Testul pe devnet nu e posibil fără utilizator: `requestAirdrop` pe
  devnet e închis (410), pe publicnode devnet e 403, iar faucet-ul USDC
  Circle e doar interfață web cu conectare de portofel.

## Cine plătește și cât

**Plătește:** oricine rulează `buyer.py` cu un keypair care deține
minimum **0,002 USDC pe Solana mainnet** (plus contul său de token USDC
deja creat). În practică, asta e tot proprietarul (Ionut), din propriul
lui portofel Phantom, sau un agent de test alimentat de el.

**Suma:** exact **0,002 USDC** per interogare, către adresa
`wSUN3w2Jj4daKDtejoS9Xj5z81HeoWZznJvEFeJhkVu` (adresa proprietarului).
Comisionul SOL îl plătește facilitatorul PayAI (fee payer), nu
cumpărătorul.

**Atenție:** spre deosebire de testul direct, aici cumpărătorul NU își
plătește sieși: USDC pleacă din portofelul cumpărătorului către adresa
proprietarului și rămâne acolo. Dacă proprietarul e și cumpărătorul de
test (plătește din Phantom către propria adresă), banii tot la el ajung
— dar prin `buyer.py` plata NU se face din Phantom, ci dintr-un fișier
keypair separat.

## Procedura exactă (mainnet, ~5 minute)

### Pasul 0 — Condiții prealabile

1. Serverul AgentPay e public și răspunde 402 (verifică cu
   `curl -s https://agentpay-x402-solana.onrender.com/v1/crypto/price?symbol=BTC`
   — trebuie HTTP 402 cu `payTo` = adresa de mai sus). URL-ul public
   stabil e cel de Render; tunelurile localhost.run sunt moarte.
2. Ai un keypair de test cu minimum 0,002 USDC pe mainnet. Două variante:
   - **A (recomandat pentru primul test real):** exportă cheia privată
     a unui cont Phantom de test (nu contul principal!) și salveaz-o ca
     JSON de 64 de bytes (format Solana CLI). **Nu trimite niciodată
     cheia nimănui; fișierul rămâne pe calculatorul tău.**
   - **B:** generează un keypair nou cu
     `.venv/bin/python buyer.py --generate-keypair buyer-keypair.json`
     și trimite-i din Phantom **0,01 USDC** la adresa lui publică
     (afișată la generare), ca să-i existe contul USDC și fondurile.
     Așteaptă confirmarea pe chain (~10 secunde).

### Pasul 1 — Dry run (fără bani, verifică construcția)

```
cd ~/workspace/idei-noi/agentpay-x402-solana
.venv/bin/python buyer.py --keypair buyer-keypair.json --dry-run
```

Trebuie să vezi: `GET no payment -> HTTP 402`, termenii corecți,
`payment built: 0.002 USDC ... tx 427 bytes`. Nimic nu se trimite.

### Pasul 2 — Plata reală prin facilitator

```
.venv/bin/python buyer.py --keypair buyer-keypair.json
```

**Rezultat așteptat (SUCCES):**

```
GET with X-PAYMENT -> HTTP 200
{"symbol": "BTC", "price_usd": <preț live>, ..., "payment": {"amount_usdc": 0.002, "settled_tx": "<semnătură>", "network": "solana"}}
```

Apoi verifică în Phantom / pe Solscan că cei 0,002 USDC au ajuns la
adresa proprietarului (sau, dacă ai plătit din contul proprietarului
către el însuși, că soldul USDC e neschimbat minus nimic — plata a fost
către tine).

### Pasul 3 — Raportează rezultatul

Notează în `SPEC.md` §6: data, semnătura tranzacției de decontare
(`settled_tx`), prețul primit. Abia după ce pasul 2 dă HTTP 200, calea
prin facilitator e dovedită și se poate lista serviciul.

## Erori posibile și ce înseamnă

| Ce vezi | Înseamnă | Ce faci |
|---|---|---|
| `invalid_exact_svm_payload_transaction_instructions_length` | Tranzacția nu are cele 3 instrucțiuni canonice | Actualizează `buyer.py` (versiune veche) — forma corectă e ComputeLimit + ComputePrice + TransferChecked |
| `transaction_simulation_failed` | Forma e bună, dar simularea pică (de obicei: cumpărătorul n-are cont USDC / fonduri) | Alimentează keypair-ul de test cu USDC și creează-i contul (pasul 0B) |
| `signature already used` / `payment already used` | Aceeași plată a fost deja decontată | E protecție anti-replay; generează o plată nouă (alt blockhash) |
| 402 cu `facilitator verify/settle failed` | Facilitatorul PayAI nu răspunde | Așteaptă și reîncearcă; dacă persistă, folosește calea directă (`payment_signature`) |
| 503 `price feed unavailable — payment not taken` | Feedul de prețuri e jos (CoinGecko + Binance) — **plata NU a fost luată**, poți reîncerca | Așteaptă un minut și reîncearcă; dacă persistă, verifică feedurile |
| 502 după decontare | **Nu ar mai trebui să se întâmple** — serverul face fetch înainte de settle din 12 dec ~13:30 | Dacă îl vezi, versiunea deployată pe Render e cea veche: fă push cu noul `server.py` și așteaptă redeployul |
| 429 pe RPC | RPC-ul public Solana e suprasolicitat | Clientul reîncearcă automat cu alt RPC; dacă persistă, așteaptă un minut |

## Ce NU face acest test

- Nu testează listarea în cataloage (se face abia după HTTP 200 aici).
- Nu testează devnet (blocat: fauceturi închise / web-only).
- Nu mută fonduri din portofelul principal al proprietarului și nu-i
  cere niciodată fraza secretă sau cheia privată.
