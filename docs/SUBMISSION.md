# LongTail Scout — 投稿包（Superteam / CoinGecko Long Tail）

状态：2026-12-08 备好。代码三模式已用真实数据验证；演示视频预览版已生成（2分19秒）。
还差：Wang 填 API 表拿到 Analyst key 后，用同一流水线重跑报告+重渲染视频（截图上的 "public dev mode" 标签会换成正式 CoinGecko API 来源），再推 GitHub 并投稿。

## 截止线
- CoinGecko 免费 Analyst API 领取表：2026-12-13 07:59 CST（https://tally.so/r/4arjxO）
- Superteam 投稿：2026-12-16 07:59 CST
- 结果公布：2026-12-22
- 奖金：AI Agents 赛道前三 $3,000 / $2,000 / $1,250 USDC

## Wang 的两步（其余 Muse 做）
1. 注册 Superteam Earn 并绑 Phantom 钱包，拿到个人主页链接：https://superteam.fun/earn/listing/long-tail-ai-agents-with-coingecko-data/
2. 填 API 表：邮箱、姓名、X @kingdex5211、Superteam 主页链接、GitHub wangyingzhang77777-prog、居住国家 China。Key 发到邮箱后，走安全入口给 Muse，不要发聊天里。

## Superteam 投稿文案（英文，可直接粘贴，链接处待填）

### Project name
LongTail Scout

### One-liner
A Solana long-tail token due-diligence and new-pool radar agent where every number is source-traced to the CoinGecko API response behind it.

### Description
LongTail Scout is an autonomous research agent for Solana's long tail of tokens. Give it a ticker, a token address, or a wallet, and it produces grounded, auditable analysis instead of vibes:

- **Due-diligence memo (`dd`)** — verification-aware token resolution (exact symbol match, CoinGecko listing / GT verification, GT Score, then liquidity), market snapshot, security flags, holder concentration, top pools, 24h drawdown, same-category comparables, and a transparent 9-factor safety score. During development it caught a look-alike BONK mint faking a $1.73M pool that liquidity-only ranking would have selected.
- **New-pool radar (`scout`)** — screens freshly created Solana pools against explicit rules (liquidity floor, volume, holder concentration, GT Score, mint authority), ranks survivors with reasons, and shows a sample of what was filtered out and why.
- **Wallet watch (`wallet`)** — read-only exposure analysis: long-tail share, value-weighted safety, exit-liquidity risk (position size vs. pool depth), and unpriced look-alike/spam tokens. It never holds keys and never signs transactions.
- **Daily brief (`brief`)** — SOL market context, trending pools, the scout watchlist, and a re-priced recheck of yesterday's saved watchlist, so the agent closes the loop on its own picks.

Every figure in every report carries a source footnote naming the CoinGecko endpoint and fetch timestamp. Missing data excludes a scoring factor and renormalizes, with coverage always reported — the agent says what it does not know.

### How CoinGecko API is used
CoinGecko data drives every number: onchain token info (GT Score, mint/freeze authority, honeypot flag, holder distribution), token pools and OHLCV (drawdown, sparkline), new/trending pools and megafilter screening, multi-token batch pricing, wallet balances, search/pools for ticker resolution, coin categories/markets for comparables, and simple/price for SOL context. Analyst-only endpoints (megafilter, top_holders, wallet balances) are used when the key is present, with labeled fallbacks otherwise. Reports credit "Market & onchain data powered by CoinGecko API."

### How Solana is used
All analyzed assets are Solana SPL tokens, pools, holders, and wallets via CoinGecko's Solana onchain endpoints (network `solana`). DD memos independently verify the SPL mint account over Solana JSON-RPC (`getAccountInfo`) and cross-check mint/freeze authority, decimals, and supply against CoinGecko token info. Wallet mode falls back to `getTokenAccountsByOwner` + `getBalance` over RPC. No custody, no signing.

### Tech / run it
Python standard library only — zero third-party dependencies. `python3 -m longtail_scout doctor | dd BONK | scout | wallet <address> | brief`. 18/18 unit tests pass. New project built from scratch during the hackathon window starting 2026-12-08.

### Links (fill at submission)
- GitHub repo: https://github.com/wangyingzhang77777-prog/longtail-scout
- Demo video: [最终版链接，API key 到账后重渲染上传]

## X build-in-public 草稿（发帖需 Wang 点头，走他的 Chrome 发）

Post 1:
Building LongTail Scout for the @coingecko_api × @superteam Long Tail hackathon 🦎
A Solana long-tail research agent where every number footnotes the exact CoinGecko API response behind it. No vibes, no black-box scores.
First catch: a look-alike BONK mint faking a $1.73M pool. Liquidity alone would have picked the scam. Verification-aware ranking didn't. 👇

Post 2:
Three modes, all live on real data:
🔎 dd — due-diligence memo with a transparent 9-factor safety score + Solana RPC cross-check
📡 scout — new-pool radar that also shows what it rejected, and why
👛 wallet — read-only exposure & exit-liquidity risk. No keys, no signing, ever

Post 3:
The daily brief re-prices yesterday's watchlist, so the agent grades its own picks.
Zero dependencies, Python stdlib only — judges can run it in two minutes.
Demo + repo dropping before the Dec 16 deadline. @coingecko_api @superteam

## 投稿前检查清单
- [ ] API key 到账 → 切正式 key 重跑 dd/scout/wallet/brief，确认报告来源标签为 CoinGecko API（非 dev mode）
- [ ] 重生成 4 张截图 + 重渲染演示视频（流水线已就绪，约 5 分钟）
- [ ] 确认仓库无真实 key（只有 .env.example 类示例），18/18 测试通过
- [x] Wang 确认仓库名 → 已推送 GitHub 公开仓库（2026-12-08）
- [ ] 上传演示视频（YouTube/Loom 等公开链接）
- [ ] Superteam 填投稿：粘贴上方文案 + 仓库/视频链接 + 绑好的钱包
- [ ] X 发 build-in-public 串（Wang 点头后 Muse 在其 Chrome 发）
