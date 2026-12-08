"""Wallet exposure watch (`scout wallet`).

Read-only analysis of a Solana wallet's long-tail exposure: position sizes,
concentration, per-token safety scores, exit-liquidity risk, and unpriced
(possible look-alike/scam) tokens. Never signs or sends transactions.

Primary data path: CoinGecko wallet balances endpoint (Analyst+).
Fallback: Solana RPC token accounts + CoinGecko multi-token pricing.
"""

from __future__ import annotations

from .cg_client import CoinGeckoClient
from .models import Holding, fmt_int, fmt_pct, fmt_price, fmt_usd
from .report import Bullets, KV, Para, Report, Section, Table
from .scoring import FLAG_DESCRIPTIONS, score_token
from .solana_rpc import RpcUnavailable, SolanaRpc
from .transport import EndpointUnavailable, TransportError

# Mints treated as "majors" (not long-tail exposure).
MAJOR_MINTS = {
    "So11111111111111111111111111111111111111112": "Wrapped SOL",
    "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v": "USDC",
    "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB": "USDT",
    "11111111111111111111111111111111": "Native SOL",
}
WSOL = "So11111111111111111111111111111111111111112"
EXIT_RISK_SHARE = 0.05  # position > 5% of token liquidity = exit risk
MIN_VALUE_USD = 1.0  # ignore dust below $1 in scoring


def _load_holdings(
    client: CoinGeckoClient, rpc: SolanaRpc | None, wallet: str, report: Report
) -> tuple[list[Holding], str]:
    """Return (holdings, data-path note)."""
    try:
        holdings, source = client.wallet_balances(wallet)
        report.add_source(source)
        return holdings, "CoinGecko wallet balances endpoint"
    except EndpointUnavailable:
        pass
    if rpc is None:
        raise TransportError(
            "Wallet balances need a CoinGecko Analyst key or a Solana RPC fallback; "
            "neither is available."
        )
    try:
        holdings, sol_balance, rpc_source = rpc.wallet_holdings(wallet)
    except RpcUnavailable as e:
        raise TransportError(
            f"Wallet data unavailable: CoinGecko wallet balances need an Analyst key, "
            f"and the Solana RPC fallback failed ({e}). Set COINGECKO_API_KEY with "
            "COINGECKO_PLAN=pro, or point SOLANA_RPC_URL at a less rate-limited endpoint."
        ) from e
    report.add_source(rpc_source)
    # Price everything (incl. native SOL via wSOL) with one multi call.
    mints = [h.mint for h in holdings] + [WSOL]
    priced, price_source = client.multi_tokens(mints)
    report.add_source(price_source)
    sol_price = priced[WSOL].price_usd if WSOL in priced else None
    for holding in holdings:
        token = priced.get(holding.mint)
        if token is not None:
            holding.symbol = token.symbol
            holding.name = token.name
            holding.price_usd = token.price_usd
            holding.liquidity_usd = token.total_liquidity_usd
            if token.price_usd is not None:
                holding.value_usd = holding.amount * token.price_usd
    if sol_balance > 0:
        holdings.append(
            Holding(
                mint="11111111111111111111111111111111",
                symbol="SOL",
                name="Native SOL",
                amount=sol_balance,
                price_usd=sol_price,
                value_usd=sol_balance * sol_price if sol_price else None,
            )
        )
    return holdings, "Solana RPC token accounts + CoinGecko multi-token pricing"


def analyze_wallet(
    client: CoinGeckoClient, wallet: str, rpc: SolanaRpc | None = None, score_limit: int = 12
) -> Report:
    report = Report(
        title="Wallet exposure watch",
        subtitle=f"Solana wallet {wallet} · read-only analysis",
    )
    holdings, data_path = _load_holdings(client, rpc, wallet, report)
    for h in holdings:
        h.is_major = h.mint in MAJOR_MINTS

    priced = [h for h in holdings if h.value_usd is not None]
    unpriced = [h for h in holdings if h.value_usd is None]
    total_value = sum(h.value_usd for h in priced)
    longtail = [h for h in priced if not h.is_major]
    longtail_value = sum(h.value_usd for h in longtail)
    longtail_share = (longtail_value / total_value * 100) if total_value else 0.0

    # Score the largest long-tail positions.
    scored = 0
    for holding in sorted(longtail, key=lambda h: h.value_usd or 0, reverse=True):
        if (holding.value_usd or 0) < MIN_VALUE_USD or scored >= score_limit:
            continue
        try:
            token, action = client.token_snapshot(holding.mint, with_ohlcv=False)
            holding.token = token
            holding.score = score_token(token, action)
            if holding.liquidity_usd is None:
                holding.liquidity_usd = token.total_liquidity_usd
            scored += 1
        except TransportError:
            continue

    weighted_score = None
    scored_holdings = [h for h in longtail if h.score is not None]
    if scored_holdings:
        weight_sum = sum(h.value_usd for h in scored_holdings)
        if weight_sum:
            weighted_score = (
                sum(h.score.total * h.value_usd for h in scored_holdings) / weight_sum
            )

    largest = max(priced, key=lambda h: h.value_usd or 0, default=None)
    largest_share = (
        (largest.value_usd / total_value * 100) if largest and total_value else None
    )

    report.sections.append(
        Section(
            "Exposure summary",
            [
                Para(f"Data path: {data_path}. Read-only — no transactions were signed or sent."),
                KV(
                    [
                        ("Total priced value", fmt_usd(total_value)),
                        ("Long-tail exposure", f"{fmt_usd(longtail_value)} ({longtail_share:.1f}% of wallet)"),
                        ("Positions (priced / unpriced)", f"{len(priced)} / {len(unpriced)}"),
                        (
                            "Largest position",
                            f"{largest.symbol or largest.mint[:8]} — {fmt_usd(largest.value_usd)} "
                            f"({largest_share:.1f}%)" if largest else "n/a",
                        ),
                        (
                            "Value-weighted safety score (long tail)",
                            f"{weighted_score:.1f}/100" if weighted_score is not None else "n/a",
                        ),
                    ]
                ),
            ],
        )
    )

    rows = []
    sorted_priced = sorted(priced, key=lambda x: x.value_usd or 0, reverse=True)
    for h in sorted_priced[:25]:
        share = (h.value_usd / total_value * 100) if total_value else 0
        score_text = f"{h.score.total:.1f}" if h.score else "—"
        flags = ", ".join(h.score.flags) if h.score and h.score.flags else ""
        exit_note = ""
        if h.liquidity_usd and h.value_usd and h.value_usd / h.liquidity_usd > EXIT_RISK_SHARE:
            ratio = h.value_usd / h.liquidity_usd * 100
            ratio_text = ">10,000%" if ratio > 10_000 else f"{ratio:.0f}%"
            exit_note = f"position is {ratio_text} of liquidity"
        rows.append(
            [
                h.symbol or h.mint[:8],
                "major" if h.is_major else "long-tail",
                fmt_usd(h.value_usd),
                f"{share:.1f}%",
                fmt_price(h.price_usd),
                fmt_usd(h.liquidity_usd),
                score_text,
                "; ".join(x for x in [flags, exit_note] if x),
            ]
        )
    if rows:
        caption = (
            f"Top 25 of {len(sorted_priced)} priced positions by value"
            if len(sorted_priced) > 25
            else ""
        )
        report.sections.append(
            Section(
                "Positions",
                [
                    Table(
                        ["Token", "Class", "Value", "Share", "Price", "Liquidity", "Score", "Flags / exit risk"],
                        rows,
                        caption=caption,
                    )
                ],
            )
        )

    notes: list[str] = []
    if longtail_share >= 50:
        notes.append(
            f"Over half the wallet ({longtail_share:.0f}%) sits in long-tail tokens — "
            "drawdowns in this segment dominate wallet volatility."
        )
    if largest_share is not None and largest_share >= 40:
        notes.append(
            f"Single-position concentration: {largest.symbol} is {largest_share:.0f}% of value."
        )
    flagged = [h for h in scored_holdings if h.score and h.score.flags]
    for h in flagged:
        for flag in h.score.flags:
            notes.append(f"{h.symbol}: {flag} — {FLAG_DESCRIPTIONS.get(flag, '')}")
    exit_risky = [
        h
        for h in priced
        if h.liquidity_usd and h.value_usd and h.value_usd / h.liquidity_usd > EXIT_RISK_SHARE
    ]
    for h in exit_risky:
        notes.append(
            f"{h.symbol}: position equals {h.value_usd / h.liquidity_usd * 100:.0f}% of the "
            "token's total DEX liquidity — a full exit would likely move the price."
        )
    if unpriced:
        notes.append(
            f"{len(unpriced)} token(s) could not be priced (no liquid pool found). "
            "Unpriced tokens are often look-alike or abandoned assets — verify before interacting."
        )
    if not notes:
        notes.append("No structural exposure warnings from the rule set.")
    report.sections.append(Section("Risk notes", [Bullets(notes)]))

    if unpriced:
        report.sections.append(
            Section(
                "Unpriced tokens",
                [
                    Table(
                        ["Mint", "Amount"],
                        [[h.mint, f"{h.amount:g}"] for h in unpriced[:20]],
                        caption="Tokens with no CoinGecko price/liquidity data",
                    )
                ],
            )
        )
    return report
