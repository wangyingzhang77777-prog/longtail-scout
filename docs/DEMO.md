# LongTail Scout — 3-minute demo script

Goal: show an agent doing real, grounded work on Solana long-tail data —
DD memo, new-pool scout, wallet watch — with every number traceable to
CoinGecko. Total runtime ≤ 3:00.

## 0:00–0:20 — Setup & doctor

```bash
export COINGECKO_API_KEY="…" COINGECKO_PLAN=pro
python3 -m longtail_scout doctor
```

Say: "Zero dependencies, Python stdlib only. Doctor confirms the Analyst
key, onchain access, megafilter availability, and Solana RPC health."

## 0:20–1:20 — Due-diligence memo (the look-alike catch)

```bash
python3 -m longtail_scout dd BONK --html reports/bonk.html
```

Open the HTML report. Walk through:
1. **Token resolution** — five "BONK" matches; a look-alike mint with a
   $1.7M pool is demoted because it is unverified (GT 46) while real BONK
   is CoinGecko-listed. "Liquidity alone would have picked the scam."
2. **Safety flags + RPC cross-check** — mint/freeze renounced, verified
   independently against the SPL mint account over Solana RPC.
3. **Holder concentration** — top 10 = 41% across 1.0M holders.
4. **Score card** — 87.7/100 with every factor's evidence printed.
5. **Sources** — point at footnotes [S1]–[S5]: endpoint + timestamp for
   every figure.

## 1:20–2:10 — New-pool scout

```bash
python3 -m longtail_scout scout --min-liquidity 10000 --require-mint-renounced --save
```

Say: "Megafilter screens server-side on the Analyst plan; survivors get
the same 9-factor score. Watchlist shows reasons and flags; the filtered
sample shows what was rejected and why — thin liquidity, concentrated
holders, live mint authority."

## 2:10–2:45 — Wallet watch

```bash
python3 -m longtail_scout wallet <address> --html reports/wallet.html
```

Say: "Read-only. Long-tail share, value-weighted safety score, positions
that are too big to exit against pool liquidity, and unpriced look-alike
tokens flagged. No keys, no signing, ever."

## 2:45–3:00 — Brief + close

```bash
python3 -m longtail_scout brief
```

Say: "The brief re-prices yesterday's watchlist, so the agent closes the
loop daily. LongTail Scout: grounded numbers, transparent rules, Solana
long tail — run it from the README in two minutes."

## Recording notes

- Use a fresh terminal, font ≥ 16pt, dark theme (reports are dark).
- Pre-run `doctor` once so the demo doesn't wait on rate limits.
- If live data is slow, fall back to `--fixtures fixtures` (recorded real
  responses, labeled as such) — say so on camera.
- Keep the HTML reports full-screen when showing score cards.
