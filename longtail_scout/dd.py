"""Token due-diligence memo builder (`scout dd`).

Given a ticker or token address, gathers market data, liquidity, holder
concentration, security flags, price action and same-category comparables,
then writes a memo in which every figure carries a source reference.
"""

from __future__ import annotations

from .cg_client import CoinGeckoClient
from .models import (
    fmt_age,
    fmt_int,
    fmt_pct,
    fmt_price,
    fmt_usd,
)
from .report import KV, Bullets, Para, Report, ScoreBlock, Section, Spark, Table
from .scoring import FLAG_DESCRIPTIONS, score_token
from .solana_rpc import RpcUnavailable, SolanaRpc
from .transport import EndpointUnavailable, TransportError

EXPLORER = "https://solscan.io"


def _authority_text(value: str | None) -> str:
    if value is None:
        return "unknown (not reported)"
    if value.lower() == "no":
        return "renounced"
    return f"ACTIVE — {value}"


def _comparables(client: CoinGeckoClient, token, report: Report) -> Section | None:
    """Same-category peers via the classic CoinGecko API.

    Method: token info gives ``coingecko_coin_id`` → /coins/{id} categories
    → /coins/markets?category=... (top peers by market cap). For tokens not
    listed on classic CoinGecko, falls back to trending-pool peers in a
    similar FDV band and says so.
    """
    section = Section("Comparables")
    if token.coingecko_coin_id:
        try:
            categories, cat_source = client.coin_categories(token.coingecko_coin_id)
            report.add_source(cat_source)
            chosen = None
            # Prefer the most specific category: Solana meme coins first.
            for name in categories:
                lowered = name.lower()
                if "solana" in lowered and "meme" in lowered:
                    chosen = name
                    break
            if chosen is None:
                for name in categories:
                    if "meme" in name.lower():
                        chosen = name
                        break
            if chosen is None and categories:
                chosen = categories[0]
            if chosen:
                category_id = client.category_id_by_name(chosen)
                if category_id:
                    rows, mkt_source = client.category_markets(category_id, per_page=10)
                    ref = report.add_source(mkt_source)
                    table_rows = []
                    for row in rows:
                        marker = " ← this token" if row["id"] == token.coingecko_coin_id else ""
                        table_rows.append(
                            [
                                f"{row['symbol']}{marker}",
                                fmt_price(row["price_usd"]),
                                fmt_usd(row["market_cap_usd"]),
                                fmt_usd(row["volume_24h_usd"]),
                                fmt_pct(row["change_24h_pct"]),
                            ]
                        )
                    section.blocks.append(
                        Para(
                            f"Category peers from CoinGecko category '{chosen}' "
                            f"(top 10 by market cap) [{ref}]. Subject token: "
                            f"{token.symbol} at {fmt_usd(token.market_cap_usd)} market cap."
                        )
                    )
                    section.blocks.append(
                        Table(
                            ["Symbol", "Price", "Market cap", "24h volume", "24h change"],
                            table_rows,
                        )
                    )
                    return section
        except TransportError:
            pass
    # Fallback: trending pools in a similar FDV band.
    try:
        pools, source = client.trending_pools()
        ref = report.add_source(source)
        fdv = token.fdv_usd or 0
        peers = [
            p
            for p in pools
            if p.fdv_usd and fdv and 0.25 * fdv <= p.fdv_usd <= 4 * fdv
            and p.base_token_address != token.address
        ][:8]
        if peers:
            section.blocks.append(
                Para(
                    "Token is not listed on classic CoinGecko categories; peers below "
                    f"are trending Solana pools in a similar FDV band (0.25x–4x of "
                    f"{fmt_usd(fdv)}) [{ref}]."
                )
            )
            section.blocks.append(
                Table(
                    ["Pool", "DEX", "FDV", "Liquidity", "24h volume", "24h change"],
                    [
                        [
                            p.name,
                            p.dex_id,
                            fmt_usd(p.fdv_usd),
                            fmt_usd(p.reserve_usd),
                            fmt_usd(p.volume_usd.get("h24")),
                            fmt_pct(p.price_change_pct.get("h24")),
                        ]
                        for p in peers
                    ],
                )
            )
            return section
    except TransportError:
        pass
    section.blocks.append(Para("No comparables available from current data sources."))
    return section


def build_dd_report(
    client: CoinGeckoClient,
    query: str,
    rpc: SolanaRpc | None = None,
    verify_rpc: bool = True,
) -> Report:
    address, candidates = client.resolve_token(query)
    token, action = client.token_snapshot(address)
    card = score_token(token, action)

    title = f"Due-diligence memo — {token.name or token.symbol or address}"
    report = Report(
        title=title,
        subtitle=f"{token.symbol} · Solana mint {address}",
    )
    market_ref = report.add_source(token.sources.get("market"))
    info_ref = report.add_source(token.sources.get("info"))
    ohlcv_ref = report.add_source(token.sources.get("ohlcv"))

    # -- resolution note ----------------------------------------------------
    if candidates and len(candidates) > 1:
        report.sections.append(
            Section(
                "Token resolution",
                [
                    Para(
                        f"Query '{query}' matched {len(candidates)} Solana tokens. "
                        "Selection is verification-aware (exact symbol match, CoinGecko "
                        "listing / GT verification, GT Score, then liquidity) because "
                        "look-alike tokens can fake deep pools. Ranked candidates:"
                    ),
                    Table(
                        ["Symbol", "Verified/listed", "GT Score", "Aggregate liquidity", "Token address"],
                        [
                            [
                                c.get("symbol") or "?",
                                "yes" if c.get("verified") else "no",
                                f"{c['gt_score']:.1f}" if c.get("gt_score") is not None else "n/a",
                                fmt_usd(c["reserve_usd"]),
                                c["address"],
                            ]
                            for c in candidates[:5]
                        ],
                    ),
                ],
            )
        )

    # -- snapshot -----------------------------------------------------------
    changes = token.price_change_pct
    report.sections.append(
        Section(
            "Snapshot",
            [
                KV(
                    [
                        ("Price", fmt_price(token.price_usd), market_ref),
                        ("Market cap", fmt_usd(token.market_cap_usd), market_ref),
                        ("Fully diluted valuation", fmt_usd(token.fdv_usd), market_ref),
                        ("Total DEX liquidity", fmt_usd(token.total_liquidity_usd), market_ref),
                        ("24h volume (all pools)", fmt_usd(token.volume_24h_usd), market_ref),
                        ("24h price change (top pool)", fmt_pct(changes.get("h24")), market_ref),
                        ("1h / 6h change", f"{fmt_pct(changes.get('h1'))} / {fmt_pct(changes.get('h6'))}", market_ref),
                        ("CoinGecko coin id", token.coingecko_coin_id or "not listed", info_ref),
                        ("Explorer", f"{EXPLORER}/token/{address}", ""),
                    ]
                )
            ],
        )
    )

    # -- safety -------------------------------------------------------------
    safety_pairs = [
        ("Mint authority", _authority_text(token.mint_authority), info_ref),
        ("Freeze authority", _authority_text(token.freeze_authority), info_ref),
        ("Honeypot flag", token.is_honeypot or "unknown", info_ref),
        ("GT Score", f"{token.gt_score:.1f}/100" if token.gt_score is not None else "n/a", info_ref),
        ("GT verified", str(token.gt_verified) if token.gt_verified is not None else "n/a", info_ref),
        ("Developer holding", fmt_pct(token.developer_holding_pct, signed=False), info_ref),
    ]
    safety_section = Section("Safety flags", [KV(safety_pairs)])
    if verify_rpc and rpc is not None:
        try:
            parsed, rpc_source = rpc.mint_authorities(address)
            rpc_ref = report.add_source(rpc_source)
            rpc_mint = parsed["mint_authority"] or "renounced"
            rpc_freeze = parsed["freeze_authority"] or "renounced"
            agree = (
                (parsed["mint_authority"] is None) == bool(token.mint_renounced)
                and (parsed["freeze_authority"] is None) == bool(token.freeze_renounced)
            )
            safety_section.blocks.append(
                Para(
                    f"Independent Solana RPC verification [{rpc_ref}]: mint authority "
                    f"{rpc_mint}, freeze authority {rpc_freeze}, decimals "
                    f"{parsed['decimals']}. RPC and CoinGecko "
                    f"{'agree' if agree else 'DISAGREE — investigate before trusting either'}."
                )
            )
        except RpcUnavailable as e:
            safety_section.blocks.append(
                Para(f"Solana RPC verification unavailable this run ({e}). CoinGecko flags above are unverified by RPC.")
            )
    report.sections.append(safety_section)

    # -- holders ------------------------------------------------------------
    dist = token.holder_distribution
    holder_pairs = [
        ("Holder count", fmt_int(token.holders_count), info_ref),
        ("Top 10 wallets", fmt_pct(token.top10_pct, signed=False), info_ref),
        ("Wallets 11–20", fmt_pct(dist.get("11_20"), signed=False), info_ref),
        ("Wallets 21–40", fmt_pct(dist.get("21_40"), signed=False), info_ref),
        ("All other wallets", fmt_pct(dist.get("rest"), signed=False), info_ref),
    ]
    holders_section = Section("Holder concentration", [KV(holder_pairs)])
    try:
        holders, holders_source = client.top_holders(address)
        href = report.add_source(holders_source)
        if holders:
            holders_section.blocks.append(
                Table(
                    ["Wallet", "Share of supply", "Value"],
                    [
                        [h["address"], fmt_pct(h["percentage"], signed=False), fmt_usd(h["value_usd"])]
                        for h in holders[:10]
                    ],
                    caption=f"Largest holders [{href}]",
                )
            )
    except EndpointUnavailable:
        holders_section.blocks.append(
            Para("Per-wallet holder list needs the Analyst top_holders endpoint; distribution above is from token info.")
        )
    except TransportError:
        pass
    report.sections.append(holders_section)

    # -- pools --------------------------------------------------------------
    if token.top_pools:
        report.sections.append(
            Section(
                "Liquidity pools",
                [
                    Table(
                        ["Pool", "DEX", "Liquidity", "24h volume", "24h change", "Age", "Buys/Sells 24h"],
                        [
                            [
                                p.name,
                                p.dex_id,
                                fmt_usd(p.reserve_usd),
                                fmt_usd(p.volume_usd.get("h24")),
                                fmt_pct(p.price_change_pct.get("h24")),
                                fmt_age(p.age_hours()),
                                f"{fmt_int((p.transactions.get('h24') or {}).get('buys'))}/"
                                f"{fmt_int((p.transactions.get('h24') or {}).get('sells'))}",
                            ]
                            for p in token.top_pools[:5]
                        ],
                        caption=f"Top pools by liquidity [{market_ref}]",
                    )
                ],
            )
        )

    # -- price action -------------------------------------------------------
    if action and action.candles:
        report.sections.append(
            Section(
                "Price action (24h, hourly)",
                [
                    Spark(action.candles, caption=f"Top-pool hourly closes, last 24h [{ohlcv_ref}]"),
                    KV(
                        [
                            ("24h high", fmt_price(action.high), ohlcv_ref),
                            ("24h low", fmt_price(action.low), ohlcv_ref),
                            ("Drawdown from 24h high", fmt_pct(action.drawdown_from_high_pct), ohlcv_ref),
                            ("24h change (open→close)", fmt_pct(action.change_pct), ohlcv_ref),
                        ]
                    ),
                ],
            )
        )

    # -- comparables --------------------------------------------------------
    comparables = _comparables(client, token, report)
    if comparables:
        report.sections.append(comparables)

    # -- score + verdict ----------------------------------------------------
    verdict_lines = [
        f"{token.symbol} scores {card.total:.1f}/100 ({card.band.lower()}) under LongTail "
        f"Scout's transparent rule set ({card.coverage})."
    ]
    if card.flags:
        verdict_lines.append("Active risk flags:")
    verdict = Section("Safety score & verdict", [ScoreBlock(card), Para(verdict_lines[0])])
    if card.flags:
        verdict.blocks.append(
            Bullets([f"{f}: {FLAG_DESCRIPTIONS.get(f, '')}" for f in card.flags])
        )
    watch = []
    if token.mint_renounced is False:
        watch.append("Mint authority is live — monitor for supply changes.")
    if token.top10_pct is not None and token.top10_pct >= 35:
        watch.append("Top-10 concentration is elevated — watch large-wallet moves.")
    if token.total_liquidity_usd is not None and token.total_liquidity_usd < 50_000:
        watch.append("Liquidity is thin — size any position against pool depth.")
    if action and (action.drawdown_from_high_pct or 0) < -25:
        watch.append("Price is well below its 24h high — check for ongoing sell pressure.")
    if not watch:
        watch.append("No structural red flags detected by the rule set; market risk still applies.")
    verdict.blocks.append(Para("Watch items:"))
    verdict.blocks.append(Bullets(watch))
    report.sections.append(verdict)
    return report
