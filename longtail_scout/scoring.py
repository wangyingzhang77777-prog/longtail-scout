"""Transparent, rule-based risk scoring.

The score is a *safety* score (higher = safer), built from nine factors.
Every factor records the raw numbers behind its points, so a reader can
audit the verdict line by line. Factors with missing data are excluded and
the total is renormalized over the factors that could be scored; coverage
is always reported. Nothing here is a black box or an LLM opinion.
"""

from __future__ import annotations

from .models import (
    PriceAction,
    ScoreCard,
    ScoreFactor,
    TokenSnapshot,
    fmt_age,
    fmt_int,
    fmt_pct,
    fmt_usd,
)


def _band(total: float) -> str:
    if total >= 75:
        return "Lower risk"
    if total >= 55:
        return "Moderate risk"
    if total >= 35:
        return "High risk"
    return "Extreme caution"


def _liquidity_factor(token: TokenSnapshot) -> ScoreFactor:
    liq = token.total_liquidity_usd
    if liq is None:
        return ScoreFactor("Liquidity depth", 0, 20, "total liquidity unavailable", available=False)
    if liq >= 1_000_000:
        pts = 20
    elif liq >= 250_000:
        pts = 16
    elif liq >= 50_000:
        pts = 12
    elif liq >= 10_000:
        pts = 7
    elif liq >= 2_000:
        pts = 3
    else:
        pts = 0
    flag = "THIN_LIQUIDITY" if liq < 10_000 else ""
    return ScoreFactor(
        "Liquidity depth",
        pts,
        20,
        f"total DEX liquidity {fmt_usd(liq)} across tracked pools",
        flag=flag,
    )


def _authority_factor(name: str, authority: str | None, flag_code: str) -> ScoreFactor:
    if authority is None:
        return ScoreFactor(name, 0, 10, "authority status unavailable", available=False)
    if authority.lower() == "no":
        return ScoreFactor(name, 10, 10, "authority renounced (reported as 'no')")
    return ScoreFactor(
        name,
        0,
        10,
        f"authority still active: {authority}",
        flag=flag_code,
    )


def _concentration_factor(token: TokenSnapshot) -> ScoreFactor:
    top10 = token.top10_pct
    if top10 is None:
        return ScoreFactor(
            "Holder concentration", 0, 15, "top-10 holder share unavailable", available=False
        )
    if top10 < 20:
        pts = 15
    elif top10 < 35:
        pts = 11
    elif top10 < 50:
        pts = 7
    elif top10 < 70:
        pts = 3
    else:
        pts = 0
    flag = "CONCENTRATED_TOP10" if top10 >= 50 else ""
    holders = f", {fmt_int(token.holders_count)} holders" if token.holders_count else ""
    return ScoreFactor(
        "Holder concentration",
        pts,
        15,
        f"top 10 wallets hold {top10:.1f}% of supply{holders}",
        flag=flag,
    )


def _gt_factor(token: TokenSnapshot) -> ScoreFactor:
    if token.gt_score is None:
        return ScoreFactor("GT Score (CoinGecko)", 0, 10, "GT Score unavailable", available=False)
    pts = round(token.gt_score / 10.0, 1)
    flag = "LOW_GT_SCORE" if token.gt_score < 40 else ""
    return ScoreFactor(
        "GT Score (CoinGecko)",
        pts,
        10,
        f"GT Score {token.gt_score:.1f}/100 (pool health, activity, holder quality composite)",
        flag=flag,
    )


def _age_factor(token: TokenSnapshot) -> ScoreFactor:
    age = token.oldest_pool_age_hours
    if age is None:
        return ScoreFactor("Track record (pool age)", 0, 10, "pool creation time unavailable", available=False)
    if age >= 24 * 180:
        pts = 10
    elif age >= 24 * 30:
        pts = 8
    elif age >= 24 * 7:
        pts = 6
    elif age >= 24:
        pts = 4
    elif age >= 1:
        pts = 2
    else:
        pts = 0
    flag = "BRAND_NEW" if age < 1 else ""
    return ScoreFactor(
        "Track record (pool age)",
        pts,
        10,
        f"oldest tracked pool is {fmt_age(age)} old",
        flag=flag,
    )


def _turnover_factor(token: TokenSnapshot) -> ScoreFactor:
    turnover = token.turnover_24h
    if turnover is None:
        return ScoreFactor("Volume/liquidity turnover", 0, 10, "volume or liquidity unavailable", available=False)
    if 0.05 <= turnover <= 3:
        pts, flag = 10, ""
    elif turnover < 0.05:
        pts, flag = 4, "STAGNANT"
    elif turnover <= 10:
        pts, flag = 7, ""
    else:
        pts, flag = 3, "WASH_RISK"
    return ScoreFactor(
        "Volume/liquidity turnover",
        pts,
        10,
        f"24h volume {fmt_usd(token.volume_24h_usd)} is {turnover:.2f}x total liquidity "
        f"{fmt_usd(token.total_liquidity_usd)}",
        flag=flag,
    )


def _flow_factor(token: TokenSnapshot) -> ScoreFactor:
    share = token.buy_share_24h
    if share is None:
        return ScoreFactor("Buy/sell flow balance", 0, 8, "transaction counts unavailable", available=False)
    tx = token.top_pools[0].transactions.get("h24", {})
    if 0.40 <= share <= 0.60:
        pts, flag = 8, ""
    elif 0.30 <= share <= 0.70:
        pts, flag = 5, ""
    else:
        pts = 2
        flag = "SELL_PRESSURE" if share < 0.30 else "ONE_SIDED_BUYING"
    return ScoreFactor(
        "Buy/sell flow balance",
        pts,
        8,
        f"top pool 24h: {fmt_int(tx.get('buys'))} buys vs {fmt_int(tx.get('sells'))} sells "
        f"({share * 100:.0f}% buys)",
        flag=flag,
    )


def _drawdown_factor(action: PriceAction | None) -> ScoreFactor:
    if action is None or action.drawdown_from_high_pct is None:
        return ScoreFactor("24h drawdown from high", 0, 7, "OHLCV unavailable", available=False)
    dd = action.drawdown_from_high_pct
    if dd > -10:
        pts, flag = 7, ""
    elif dd > -25:
        pts, flag = 5, ""
    elif dd > -50:
        pts, flag = 2, ""
    else:
        pts, flag = 0, "CRASH_24H"
    return ScoreFactor(
        "24h drawdown from high",
        pts,
        7,
        f"price is {fmt_pct(dd)} below the 24h high (hourly OHLCV, top pool)",
        flag=flag,
    )


def score_token(token: TokenSnapshot, action: PriceAction | None = None) -> ScoreCard:
    factors = [
        _liquidity_factor(token),
        _authority_factor("Mint authority", token.mint_authority, "MINT_ACTIVE"),
        _authority_factor("Freeze authority", token.freeze_authority, "FREEZE_ACTIVE"),
        _concentration_factor(token),
        _gt_factor(token),
        _age_factor(token),
        _turnover_factor(token),
        _flow_factor(token),
        _drawdown_factor(action),
    ]
    # Extra hard flags that do not carry points of their own.
    extra_flags: list[str] = []
    if token.is_honeypot == "yes":
        extra_flags.append("HONEYPOT")
    if token.developer_holding_pct is not None and token.developer_holding_pct >= 10:
        extra_flags.append("DEV_HOLDING_HIGH")

    card = ScoreCard(total=0, band="")
    card.factors = factors
    available_max = card.available_max
    card.total = round(card.earned / available_max * 100, 1) if available_max else 0.0
    card.band = _band(card.total)
    scored = sum(1 for f in factors if f.available)
    card.coverage = f"{scored}/{len(factors)} factors scored"
    card.flags = [f.flag for f in factors if f.flag] + extra_flags
    if "HONEYPOT" in card.flags:
        card.band = "Extreme caution"
    return card


FLAG_DESCRIPTIONS = {
    "MINT_ACTIVE": "Mint authority is still active — supply can be inflated by the authority holder.",
    "FREEZE_ACTIVE": "Freeze authority is still active — token accounts can be frozen.",
    "THIN_LIQUIDITY": "Total DEX liquidity under $10K — exits can move the price sharply.",
    "CONCENTRATED_TOP10": "Top 10 wallets hold 50%+ of supply — a few wallets can crash the price.",
    "LOW_GT_SCORE": "CoinGecko GT Score under 40 — weak pool health/activity composite.",
    "BRAND_NEW": "Oldest pool is under 1 hour old — no track record yet.",
    "STAGNANT": "24h volume under 5% of liquidity — little real trading interest.",
    "WASH_RISK": "24h volume over 10x liquidity — possible wash trading.",
    "SELL_PRESSURE": "Sells dominate 24h flow (buys under 30%).",
    "ONE_SIDED_BUYING": "Buys dominate 24h flow (over 70%) — momentum may be artificial.",
    "CRASH_24H": "Price is 50%+ below its 24h high.",
    "HONEYPOT": "Flagged as a honeypot — buys may not be sellable.",
    "DEV_HOLDING_HIGH": "Developer wallet holds 10%+ of supply.",
}
