# LongTail Scout — Solana Long-Tail Token Due-Diligence & New-Pool Radar Agent

**LongTail Scout** is an autonomous research agent for Solana's long tail of
tokens. Give it a ticker, a token address, or a wallet, and it produces
grounded, source-traced analysis: due-diligence memos, a screened new-pool
watchlist, wallet exposure reports, and a daily brief. Every number in every
report carries a footnote to the exact CoinGecko API response behind it —
no invented figures, no black-box scores.

Built for the CoinGecko **Long Tail: AI Agents with Coingecko Data**
hackathon (Superteam Earn, Dec 2026). New project, built from scratch
during the hackathon window (starting 2026-12-08).

![DD memo screenshot](docs/screenshots/dd-bonk.png)

## What it does

| Command | What you get |
|---|---|
| `dd <ticker\|address>` | Due-diligence memo: market snapshot, security flags (mint/freeze authority, honeypot, GT Score), holder concentration, top liquidity pools, 24h price action with drawdown, same-category comparables, and a transparent 9-factor safety score with a verdict and watch items. |
| `scout` | New-pool radar: screens freshly created Solana pools against your rules (liquidity floor, volume, holder concentration, GT Score, mint authority), scores survivors, and prints a ranked watchlist with reasons — plus a sample of what was filtered out and why. |
| `wallet <address>` | Read-only wallet exposure watch: position sizes, long-tail share, concentration, per-token safety scores, exit-liquidity risk (position vs. pool depth), and unpriced look-alike/spam tokens. Never signs or sends transactions. |
| `brief` | Daily brief: SOL market context, trending pools, the scout watchlist, and a re-priced recheck of yesterday's saved watchlist. |
| `doctor` | Connectivity/plan check: ping, onchain token fetch, Analyst endpoint availability, Solana RPC health. |

Ticker resolution is **verification-aware**: look-alike scam tokens often
fake deep pools (during development, a `BonkUg9t…` mint with a $1.7M pool
outranked real BONK pools by liquidity). LongTail Scout ranks candidates by
exact symbol match, CoinGecko listing / GT verification, GT Score, then
liquidity — and shows its work in the memo.

## How Coingecko API is used

CoinGecko data drives every number in the product. Base URL
`https://pro-api.coingecko.com/api/v3`, header `x-cg-pro-api-key`
(Analyst plan). Network ID for Solana onchain paths: `solana`.

| Endpoint | Used for | Plan |
|---|---|---|
| `GET /onchain/networks/solana/tokens/{address}?include=top_pools` | Price, FDV, market cap, total liquidity, 24h volume, top pools (reserves, buy/sell counts, price changes) | All |
| `GET /onchain/networks/solana/tokens/{address}/info` | GT Score, mint/freeze authority, honeypot flag, holder count + top-10 distribution, developer holding, categories, CoinGecko coin id | All |
| `GET /onchain/networks/solana/tokens/{address}/pools` | Full pool list per token | All |
| `GET /onchain/networks/solana/tokens/{address}/top_holders` | Per-wallet largest holders in DD memos | Analyst+ |
| `GET /onchain/networks/solana/tokens/multi/{addresses}` | Batch pricing for wallet scans and brief rechecks (30/call public, 50/call pro) | All |
| `GET /onchain/networks/solana/pools/{pool}/ohlcv/{timeframe}` | 24h drawdown from high, price-action sparkline | All |
| `GET /onchain/pools/megafilter` | Server-side new-pool screening (liquidity, volume, pool age, GT checks) | Analyst+ |
| `GET /onchain/networks/solana/new_pools` | New-pool universe (fallback when megafilter is unavailable) | All |
| `GET /onchain/networks/solana/trending_pools` | Brief market context + FDV-band comparables fallback | All |
| `GET /onchain/search/pools` | Ticker/name → token resolution | All |
| `GET /onchain/wallets/{address}/balances?networks=solana` | Wallet holdings (top 50 by value) | Analyst+ |
| `GET /coins/{id}`, `GET /coins/categories`, `GET /coins/markets` | Same-category comparables in DD memos | All |
| `GET /simple/price` | SOL context in the daily brief | All |
| `GET /ping` | `doctor` health check | All |

**Attribution:** Market & onchain data powered by CoinGecko API (shown in
every report).

**Public dev mode:** without an API key, the agent still runs end-to-end for
evaluation: classic endpoints use the public CoinGecko API and onchain
paths use CoinGecko's public GeckoTerminal mirror (same JSON:API schema and
underlying onchain dataset). Analyst-only endpoints then fall back to
equivalent local logic (new-pools + local filters instead of megafilter;
holder distribution instead of top_holders; Solana RPC + multi-token
pricing instead of wallet balances). Every report labels which provider
actually served each figure — mirror responses are never disguised as
keyed CoinGecko responses. Set `COINGECKO_API_KEY` to switch to the
CoinGecko API directly and unlock the Analyst endpoints.

## How Solana is used

- **Solana onchain data is the subject**: every token, pool, holder and
  wallet analyzed is a Solana (SPL) asset, fetched via CoinGecko's Solana
  onchain endpoints (network `solana`).
- **Read-only Solana JSON-RPC verification**: DD memos independently parse
  the SPL mint account via `getAccountInfo` (mint/freeze authority,
  decimals, supply) and cross-check it against CoinGecko token info,
  reporting agreement or disagreement.
- **Wallet analysis over RPC fallback**: `getTokenAccountsByOwner` (SPL
  Token + Token-2022 programs) and `getBalance` enumerate holdings when
  the CoinGecko wallet endpoint is unavailable.
- **No custody, no signing**: the agent never holds keys and never sends
  transactions. Wallet mode is analysis-only by design.

## Scoring engine

A transparent 9-factor safety score (0–100, higher = safer). Each factor
prints its raw inputs, so the verdict can be audited line by line. Missing
data excludes the factor and renormalizes; coverage is always reported.

| Factor | Max | What it measures |
|---|---|---|
| Liquidity depth | 20 | Total DEX liquidity tiers ($2K → $1M+) |
| Mint authority | 10 | Renounced = full points; active = flag |
| Freeze authority | 10 | Renounced = full points; active = flag |
| Holder concentration | 15 | Top-10 wallet share of supply |
| GT Score | 10 | CoinGecko GT Score / 10 |
| Track record | 10 | Oldest pool age (minutes → 180d+) |
| Turnover | 10 | 24h volume ÷ liquidity (wash-trading guard) |
| Flow balance | 8 | Buy share of 24h transactions |
| 24h drawdown | 7 | Distance below 24h high (hourly OHLCV) |

Hard flags (mint active, thin liquidity, top-10 ≥ 50%, crash, wash risk,
developer holding ≥ 10%, honeypot, …) are reported alongside the score and
feed the scout's rejection rules.

## Architecture

```mermaid
flowchart LR
    CLI[CLI: dd / scout / wallet / brief / doctor] --> DD[DD memo builder]
    CLI --> SC[Scout + brief]
    CLI --> WA[Wallet analyzer]
    DD --> CG[CoinGecko client]
    SC --> CG
    WA --> CG
    DD --> RPC[Solana RPC verifier]
    WA --> RPC
    CG --> T{Transport}
    T -->|Analyst key| PRO[pro-api.coingecko.com]
    T -->|Demo key| DEMO[api.coingecko.com]
    T -->|no key| PUB[Public CoinGecko + GeckoTerminal mirror]
    T -->|tests| FIX[Recorded fixtures]
    DD --> SCORE[9-factor scoring engine]
    SC --> SCORE
    WA --> SCORE
    SCORE --> RPT[Report model]
    RPT --> TXT[Text]
    RPT --> HTML[Standalone HTML + SVG sparkline]
    RPT --> JSON[JSON]
```

## Setup

Requirements: Python 3.10+. **Zero third-party dependencies** (standard
library only).

```bash
git clone <this-repo>
cd coingecko-longtail

# 1) Configure your CoinGecko key (Analyst plan recommended)
cp .env.example .env   # then fill in COINGECKO_API_KEY, or:
export COINGECKO_API_KEY="your-key"
export COINGECKO_PLAN=pro

# 2) Verify connectivity and plan features
python3 -m longtail_scout doctor

# 3) Run the three modes
python3 -m longtail_scout dd BONK --html reports/bonk.html
python3 -m longtail_scout scout --min-liquidity 10000 --save
python3 -m longtail_scout wallet <solana-wallet-address> --html reports/wallet.html
python3 -m longtail_scout brief --html reports/brief.html
```

No key handy? Everything above also runs in public dev mode (see "How
Coingecko API is used"). For a fully offline run against recorded real API
responses:

```bash
python3 -m longtail_scout dd BONK --fixtures fixtures
python3 -m unittest discover -s tests -v
```

### Screening rules

`scout` accepts flags (`--min-liquidity`, `--min-volume`,
`--max-age-hours`, `--max-top10`, `--min-gt`, `--require-mint-renounced`)
or a JSON rules file (`--rules rules.json`):

```json
{
  "min_liquidity_usd": 10000,
  "min_volume_24h_usd": 2500,
  "max_pool_age_hours": 48,
  "max_top10_pct": 60,
  "min_gt_score": 40,
  "require_mint_renounced": true
}
```

## Demo walkthrough

See [docs/DEMO.md](docs/DEMO.md) for the 3-minute demo script and the
exact commands. Sample outputs generated during development (real data,
2026-12-08) are in [reports/](reports/).

![Scout watchlist screenshot](docs/screenshots/scout.png)
![Wallet exposure screenshot](docs/screenshots/wallet.png)

## Data integrity

- Every figure carries a source footnote: provider, endpoint, fetch
  timestamp (UTC). HTML/JSON reports include the full source list.
- Scores show their inputs; nothing is generated by an LLM at runtime.
- Tests replay **recorded real API responses** (`fixtures/`, with capture
  provenance in `fixtures/manifest.json`) — no fabricated market data.
- API keys are read from the environment only; the repo ships
  `.env.example` with placeholders.

## Project layout

```
longtail_scout/
  cli.py          # dd / scout / wallet / brief / doctor
  cg_client.py    # CoinGecko endpoints + JSON:API parsing
  transport.py    # pro / demo / public / fixture transports
  solana_rpc.py   # read-only RPC: mint parsing, wallet accounts
  scoring.py      # transparent 9-factor safety score
  dd.py           # due-diligence memo builder
  scout.py        # new-pool radar + daily brief
  wallet.py       # wallet exposure analysis
  report.py       # text / HTML / JSON renderers with source footnotes
  models.py       # snapshots with provenance + formatting
tests/            # unit tests (scoring, parsing, RPC, wallet math)
fixtures/         # recorded real API responses for tests/offline runs
reports/          # sample generated reports
docs/             # demo script + screenshots
```

## Built during the hackathon

LongTail Scout is a new project built during the Long Tail hackathon
window (from 2026-12-08). The scoring approach was informed by the
author's earlier market-radar experiments, but all code in this repo was
written fresh for this track.

## Limitations & roadmap

- Analyst endpoints (megafilter, top_holders, wallet balances) activate
  automatically once an Analyst key is configured; public-mode fallbacks
  are labeled in reports.
- Public Solana RPC endpoints are rate-limited; set `SOLANA_RPC_URL` to a
  dedicated endpoint for heavy wallet scans.
- Roadmap: Telegram/Discord push for scout alerts, watchlist change
  alerts in the brief, holder-chart trend factor, and a hosted dashboard.

## License

MIT. Market & onchain data powered by CoinGecko API. LongTail Scout is a
research tool, not financial advice.
