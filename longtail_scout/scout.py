"""New-pool radar (`scout scout`) and daily brief (`scout brief`).

Screens freshly created Solana pools against transparent rules, drops
obvious risks, scores survivors with the same engine as the DD memo, and
emits a ranked watchlist with reasons. With an Analyst key the universe
comes from the CoinGecko megafilter endpoint (server-side filters);
otherwise it falls back to the new-pools feed plus identical local rules.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass

from .cg_client import CoinGeckoClient
from .models import PoolSnapshot, TokenSnapshot, fmt_age, fmt_pct, fmt_usd
from .report import Bullets, KV, Para, Report, Section, Table
from .scoring import FLAG_DESCRIPTIONS, score_token
from .transport import EndpointUnavailable, TransportError

STATE_PATH = os.path.join(os.path.expanduser("~"), ".longtail_scout", "watchlist.json")


@dataclass
class ScoutRules:
    min_liquidity_usd: float = 5_000
    min_volume_24h_usd: float = 1_000
    max_pool_age_hours: float = 72
    max_top10_pct: float = 70
    min_gt_score: float = 0  # 0 = no GT floor
    require_mint_renounced: bool = False
    max_fdv_usd: float | None = None
    enrich_limit: int = 15  # max token-info enrichments per run (rate limits)

    @classmethod
    def from_json(cls, path: str) -> "ScoutRules":
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})

    def describe(self) -> str:
        parts = [
            f"liquidity ≥ {fmt_usd(self.min_liquidity_usd)}",
            f"24h volume ≥ {fmt_usd(self.min_volume_24h_usd)}",
            f"pool age ≤ {self.max_pool_age_hours:g}h",
            f"top-10 holders ≤ {self.max_top10_pct:g}%",
        ]
        if self.min_gt_score:
            parts.append(f"GT Score ≥ {self.min_gt_score:g}")
        if self.require_mint_renounced:
            parts.append("mint authority renounced")
        if self.max_fdv_usd:
            parts.append(f"FDV ≤ {fmt_usd(self.max_fdv_usd)}")
        return "; ".join(parts)


@dataclass
class ScoutCandidate:
    pool: PoolSnapshot
    token: TokenSnapshot
    card: object  # ScoreCard
    reasons: list
    rejected: str = ""  # rejection reason when filtered out


def _pool_level_reject(pool: PoolSnapshot, rules: ScoutRules) -> str:
    if pool.reserve_usd is None or pool.reserve_usd < rules.min_liquidity_usd:
        return f"liquidity {fmt_usd(pool.reserve_usd)} below floor {fmt_usd(rules.min_liquidity_usd)}"
    vol = pool.volume_usd.get("h24") or 0
    if vol < rules.min_volume_24h_usd:
        return f"24h volume {fmt_usd(vol)} below floor {fmt_usd(rules.min_volume_24h_usd)}"
    age = pool.age_hours()
    if age is not None and age > rules.max_pool_age_hours:
        return f"pool age {fmt_age(age)} over {rules.max_pool_age_hours:g}h window"
    if rules.max_fdv_usd and pool.fdv_usd and pool.fdv_usd > rules.max_fdv_usd:
        return f"FDV {fmt_usd(pool.fdv_usd)} over cap {fmt_usd(rules.max_fdv_usd)}"
    return ""


def _token_level_reject(token: TokenSnapshot, rules: ScoutRules) -> str:
    if token.top10_pct is not None and token.top10_pct > rules.max_top10_pct:
        return f"top-10 holders {token.top10_pct:.1f}% over {rules.max_top10_pct:g}% cap"
    if rules.min_gt_score and (token.gt_score is None or token.gt_score < rules.min_gt_score):
        return f"GT Score {token.gt_score} below {rules.min_gt_score:g} floor"
    if rules.require_mint_renounced and token.mint_renounced is not True:
        return "mint authority not renounced"
    if token.is_honeypot == "yes":
        return "flagged as honeypot"
    return ""


def _reasons(candidate: ScoutCandidate) -> list[str]:
    token, pool, card = candidate.token, candidate.pool, candidate.card
    reasons = []
    strong = sorted(
        (
            f
            for f in card.factors
            if f.available and f.max_points and f.points / f.max_points >= 0.5
        ),
        key=lambda f: f.points / f.max_points,
        reverse=True,
    )[:3]
    for f in strong:
        reasons.append(f"{f.name}: {f.evidence}")
    if not strong:
        reasons.append(
            "Passed the hard filters, but no safety factor scored strongly — "
            "treat as speculative until it builds a track record."
        )
    reasons.append(
        f"pool {pool.name} on {pool.dex_id}, liquidity {fmt_usd(pool.reserve_usd)}, "
        f"24h volume {fmt_usd(pool.volume_usd.get('h24'))}, age {fmt_age(pool.age_hours())}"
    )
    return reasons


def run_scout(
    client: CoinGeckoClient, rules: ScoutRules, pages: int = 2
) -> tuple[list[ScoutCandidate], list[ScoutCandidate], str, object]:
    """Return (accepted, rejected, universe_note, universe_source)."""
    universe_note = ""
    try:
        pools, source = client.megafilter(
            reserve_usd_min=int(rules.min_liquidity_usd),
            volume_24h_usd_min=int(rules.min_volume_24h_usd),
            pool_age_max=rules.max_pool_age_hours,
            sort="volume_24h_usd_desc",
        )
        universe_note = "Universe: CoinGecko megafilter (Analyst server-side screening)."
    except EndpointUnavailable:
        pools, source = client.new_pools(pages=pages)
        universe_note = (
            "Universe: new-pools feed with identical local rules "
            "(megafilter needs an Analyst key)."
        )

    accepted: list[ScoutCandidate] = []
    rejected: list[ScoutCandidate] = []
    seen_tokens: set[str] = set()
    enriched = 0

    # Pool-level filter first (cheap), then enrich survivors with token info.
    survivors = []
    for pool in pools:
        if not pool.base_token_address or pool.base_token_address in seen_tokens:
            continue
        seen_tokens.add(pool.base_token_address)
        reason = _pool_level_reject(pool, rules)
        if reason:
            rejected.append(
                ScoutCandidate(pool, TokenSnapshot(address=pool.base_token_address), None, [], reason)
            )
        else:
            survivors.append(pool)

    survivors.sort(key=lambda p: p.volume_usd.get("h24") or 0, reverse=True)
    for pool in survivors:
        if enriched >= rules.enrich_limit:
            rejected.append(
                ScoutCandidate(
                    pool,
                    TokenSnapshot(address=pool.base_token_address),
                    None,
                    [],
                    "not enriched (per-run enrichment limit reached)",
                )
            )
            continue
        try:
            token, action = client.token_snapshot(pool.base_token_address, with_ohlcv=False)
        except TransportError as e:
            rejected.append(
                ScoutCandidate(
                    pool,
                    TokenSnapshot(address=pool.base_token_address),
                    None,
                    [],
                    f"token data unavailable ({e})",
                )
            )
            continue
        enriched += 1
        # Pool-level turnover/flow should reflect the scouted pool.
        token.top_pools = [pool] + [p for p in token.top_pools if p.address != pool.address]
        reason = _token_level_reject(token, rules)
        card = score_token(token, action)
        candidate = ScoutCandidate(pool, token, card, [], reason)
        if reason:
            rejected.append(candidate)
        else:
            candidate.reasons = _reasons(candidate)
            accepted.append(candidate)

    accepted.sort(key=lambda c: c.card.total, reverse=True)
    return accepted, rejected, universe_note, source


def save_watchlist(accepted: list[ScoutCandidate], path: str = STATE_PATH) -> str:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    data = [
        {
            "address": c.token.address,
            "symbol": c.token.symbol,
            "score": c.card.total,
            "price_usd": c.token.price_usd,
            "liquidity_usd": c.token.total_liquidity_usd,
        }
        for c in accepted
    ]
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    return path


def load_watchlist(path: str = STATE_PATH) -> list[dict]:
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def build_scout_report(
    client: CoinGeckoClient, rules: ScoutRules, pages: int = 2, save: bool = False
) -> Report:
    accepted, rejected, universe_note, source = run_scout(client, rules, pages)
    report = Report(
        title="New-pool scout — Solana long tail",
        subtitle=f"{len(accepted)} candidates passed screening · {len(rejected)} filtered out",
    )
    ref = report.add_source(source)
    report.sections.append(
        Section(
            "Screening rules",
            [
                Para(f"{universe_note} [{ref}]"),
                Para(f"Rules: {rules.describe()}. Survivors are scored with the same "
                     "transparent 9-factor engine as the DD memo."),
            ],
        )
    )
    if accepted:
        rows = []
        for c in accepted:
            flags = ", ".join(c.card.flags) if c.card.flags else "none"
            rows.append(
                [
                    c.token.symbol or c.pool.name,
                    f"{c.card.total:.1f} ({c.card.band})",
                    fmt_usd(c.pool.reserve_usd),
                    fmt_usd(c.pool.volume_usd.get("h24")),
                    fmt_pct(c.pool.price_change_pct.get("h24")),
                    fmt_age(c.pool.age_hours()),
                    flags,
                ]
            )
        watch = Section(
            "Watchlist (ranked by safety score)",
            [
                Table(
                    ["Token", "Score", "Liquidity", "24h volume", "24h change", "Pool age", "Flags"],
                    rows,
                )
            ],
        )
        for c in accepted:
            refs = []
            for group in ("market", "info"):
                ref = report.add_source(c.token.sources.get(group))
                if ref:
                    refs.append(f"[{ref}]")
            watch.blocks.append(
                Para(f"{c.token.symbol} ({c.token.address}) — why it passed: {' '.join(refs)}")
            )
            watch.blocks.append(Bullets(c.reasons))
            if c.card.flags:
                watch.blocks.append(
                    Bullets(
                        [f"⚠ {f}: {FLAG_DESCRIPTIONS.get(f, '')}" for f in c.card.flags]
                    )
                )
        report.sections.append(watch)
    else:
        report.sections.append(
            Section(
                "Watchlist",
                [Para("No new pools passed the current rules. Loosen thresholds or check again later — an empty watchlist is a valid result.")],
            )
        )
    if rejected:
        report.sections.append(
            Section(
                "Filtered out (sample)",
                [
                    Table(
                        ["Pool", "Reason"],
                        [[c.pool.name, c.rejected] for c in rejected[:10]],
                        caption=f"Showing 10 of {len(rejected)} filtered pools",
                    )
                ],
            )
        )
    if save and accepted:
        path = save_watchlist(accepted)
        report.sections.append(
            Section("State", [Para(f"Watchlist saved to {path} for tomorrow's brief recheck.")])
        )
    return report


def build_brief_report(client: CoinGeckoClient, rules: ScoutRules) -> Report:
    """Daily brief: market context + scout results + watchlist recheck."""
    report = Report(title="Daily brief — Solana long tail", subtitle="LongTail Scout morning brief")

    # Build the scout report first and register its sources in order, so the
    # [S#] refs baked into its text stay valid after merging.
    scout_report = build_scout_report(client, rules)
    for source in scout_report.sources:
        report.add_source(source)

    # Market context: SOL price + trending pools.
    context_blocks = []
    try:
        prices, price_source = client.simple_price(["solana"])
        ref = report.add_source(price_source)
        sol = prices.get("solana", {})
        context_blocks.append(
            KV(
                [
                    ("SOL price", fmt_usd(sol.get("usd"), compact=False), ref),
                    ("SOL 24h change", fmt_pct(sol.get("usd_24h_change")), ref),
                ]
            )
        )
    except TransportError:
        pass
    try:
        trending, trend_source = client.trending_pools()
        ref = report.add_source(trend_source)
        context_blocks.append(
            Table(
                ["Trending pool", "DEX", "Liquidity", "24h volume", "24h change"],
                [
                    [
                        p.name,
                        p.dex_id,
                        fmt_usd(p.reserve_usd),
                        fmt_usd(p.volume_usd.get("h24")),
                        fmt_pct(p.price_change_pct.get("h24")),
                    ]
                    for p in trending[:5]
                ],
                caption=f"Top trending Solana pools [{ref}]",
            )
        )
    except TransportError:
        pass
    if context_blocks:
        report.sections.append(Section("Market context", context_blocks))

    # Scout sections (sources already registered above, in order).
    for section in scout_report.sections:
        report.sections.append(section)

    # Watchlist recheck.
    saved = load_watchlist()
    if saved:
        try:
            current, source = client.multi_tokens([s["address"] for s in saved])
            ref = report.add_source(source)
            rows = []
            for entry in saved:
                token = current.get(entry["address"])
                if token is None:
                    rows.append([entry["symbol"], "not found", "—", "—"])
                    continue
                old_price = entry.get("price_usd")
                change = None
                if old_price and token.price_usd:
                    change = (token.price_usd - old_price) / old_price * 100
                rows.append(
                    [
                        entry["symbol"],
                        fmt_pct(change),
                        fmt_usd(token.total_liquidity_usd),
                        f"{entry['score']:.1f}",
                    ]
                )
            report.sections.append(
                Section(
                    "Watchlist recheck",
                    [
                        Table(
                            ["Token", "Price change since saved", "Liquidity now", "Score when saved"],
                            rows,
                            caption=f"Re-priced via multi-token endpoint [{ref}]",
                        )
                    ],
                )
            )
        except TransportError:
            pass
    return report
