"""Data models with provenance.

Every snapshot carries ``sources``: a mapping from a field-group name to the
:class:`Source` (endpoint + fetch time + provider) the numbers came from.
Reports render these as footnotes so a reader can trace any figure back to
the exact API response behind it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone


def utcnow_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass
class Source:
    """Provenance for a group of figures."""

    provider: str  # e.g. "CoinGecko API (Analyst)", "CoinGecko public mirror (GeckoTerminal)", "Solana RPC"
    endpoint: str  # e.g. "GET /onchain/networks/solana/tokens/{address}/info"
    fetched_at: str  # ISO-8601 UTC
    note: str = ""

    def label(self) -> str:
        base = f"{self.provider} · {self.endpoint} · fetched {self.fetched_at}"
        return f"{base} · {self.note}" if self.note else base


@dataclass
class PoolSnapshot:
    address: str
    name: str
    dex_id: str = ""
    base_token_address: str = ""
    quote_token_address: str = ""
    created_at: str = ""  # ISO-8601
    reserve_usd: float | None = None
    fdv_usd: float | None = None
    market_cap_usd: float | None = None
    base_price_usd: float | None = None
    volume_usd: dict = field(default_factory=dict)  # window -> usd
    price_change_pct: dict = field(default_factory=dict)  # window -> pct
    transactions: dict = field(default_factory=dict)  # window -> {buys, sells, buyers, sellers}

    def age_hours(self, now: datetime | None = None) -> float | None:
        if not self.created_at:
            return None
        try:
            created = datetime.fromisoformat(self.created_at.replace("Z", "+00:00"))
        except ValueError:
            return None
        now = now or datetime.now(timezone.utc)
        return max(0.0, (now - created).total_seconds() / 3600.0)


@dataclass
class TokenSnapshot:
    address: str
    name: str = ""
    symbol: str = ""
    decimals: int | None = None
    coingecko_coin_id: str | None = None
    image_url: str = ""
    # market
    price_usd: float | None = None
    fdv_usd: float | None = None
    market_cap_usd: float | None = None
    total_liquidity_usd: float | None = None
    volume_24h_usd: float | None = None
    price_change_pct: dict = field(default_factory=dict)
    # safety / holders (from token info)
    gt_score: float | None = None
    gt_verified: bool | None = None
    mint_authority: str | None = None  # "no" when renounced, else authority address / None unknown
    freeze_authority: str | None = None
    is_honeypot: str | None = None  # "yes" / "no" / "unknown"
    holders_count: int | None = None
    top10_pct: float | None = None
    holder_distribution: dict = field(default_factory=dict)
    developer_holding_pct: float | None = None
    categories: list = field(default_factory=list)
    # pools
    top_pools: list = field(default_factory=list)  # list[PoolSnapshot]
    # provenance
    sources: dict = field(default_factory=dict)  # group name -> Source

    @property
    def mint_renounced(self) -> bool | None:
        if self.mint_authority is None:
            return None
        return self.mint_authority.lower() == "no"

    @property
    def freeze_renounced(self) -> bool | None:
        if self.freeze_authority is None:
            return None
        return self.freeze_authority.lower() == "no"

    @property
    def oldest_pool_age_hours(self) -> float | None:
        ages = [p.age_hours() for p in self.top_pools]
        ages = [a for a in ages if a is not None]
        return max(ages) if ages else None

    @property
    def turnover_24h(self) -> float | None:
        """24h volume / total liquidity. >10 suggests wash trading."""
        if self.volume_24h_usd is None or not self.total_liquidity_usd:
            return None
        return self.volume_24h_usd / self.total_liquidity_usd

    @property
    def buy_share_24h(self) -> float | None:
        """Share of buys among 24h transactions on the top pool."""
        if not self.top_pools:
            return None
        tx = self.top_pools[0].transactions.get("h24") or {}
        buys, sells = tx.get("buys"), tx.get("sells")
        if buys is None or sells is None or (buys + sells) == 0:
            return None
        return buys / (buys + sells)


@dataclass
class Candle:
    ts: int  # unix seconds
    open: float
    high: float
    low: float
    close: float
    volume: float


@dataclass
class PriceAction:
    candles: list = field(default_factory=list)  # list[Candle], ascending time
    timeframe: str = "hour"

    @property
    def high(self) -> float | None:
        return max((c.high for c in self.candles), default=None)

    @property
    def low(self) -> float | None:
        return min((c.low for c in self.candles), default=None)

    @property
    def last_close(self) -> float | None:
        return self.candles[-1].close if self.candles else None

    @property
    def drawdown_from_high_pct(self) -> float | None:
        h, last = self.high, self.last_close
        if not h or last is None:
            return None
        return (last - h) / h * 100.0

    @property
    def change_pct(self) -> float | None:
        if len(self.candles) < 2:
            return None
        first, last = self.candles[0].open, self.candles[-1].close
        if not first:
            return None
        return (last - first) / first * 100.0


@dataclass
class ScoreFactor:
    name: str
    points: float
    max_points: float
    evidence: str  # human-readable justification with the raw numbers
    available: bool = True  # False when the underlying data was missing
    flag: str = ""  # risk flag code, e.g. "MINT_ACTIVE"


@dataclass
class ScoreCard:
    total: float  # 0-100, renormalized over available factors
    band: str  # "Lower risk" / "Moderate risk" / "High risk" / "Extreme caution"
    factors: list = field(default_factory=list)  # list[ScoreFactor]
    flags: list = field(default_factory=list)  # list[str] flag codes
    coverage: str = ""  # e.g. "8/9 factors scored"

    @property
    def earned(self) -> float:
        return sum(f.points for f in self.factors if f.available)

    @property
    def available_max(self) -> float:
        return sum(f.max_points for f in self.factors if f.available)


@dataclass
class Holding:
    mint: str
    symbol: str = ""
    name: str = ""
    amount: float = 0.0  # UI amount (decimals applied)
    price_usd: float | None = None
    value_usd: float | None = None
    change_24h_pct: float | None = None
    liquidity_usd: float | None = None
    is_major: bool = False
    token: TokenSnapshot | None = None
    score: ScoreCard | None = None


# --------------------------------------------------------------------------
# Formatting helpers
# --------------------------------------------------------------------------

def fmt_usd(value: float | None, *, compact: bool = True) -> str:
    if value is None:
        return "n/a"
    sign = "-" if value < 0 else ""
    v = abs(value)
    if compact:
        if v >= 1e9:
            return f"{sign}${v / 1e9:,.2f}B"
        if v >= 1e6:
            return f"{sign}${v / 1e6:,.2f}M"
        if v >= 1e3:
            return f"{sign}${v / 1e3:,.1f}K"
    return f"{sign}${v:,.2f}"


def fmt_price(value: float | None) -> str:
    if value is None:
        return "n/a"
    if value == 0:
        return "$0"
    if abs(value) >= 1:
        return f"${value:,.4f}".rstrip("0").rstrip(".")
    if abs(value) >= 0.01:
        return f"${value:.4f}".rstrip("0").rstrip(".")
    # micro prices: plain decimal, no scientific notation
    text = f"{value:.10f}".rstrip("0")
    return f"${text}"


def fmt_pct(value: float | None, *, signed: bool = True) -> str:
    if value is None:
        return "n/a"
    if signed:
        return f"{value:+,.2f}%"
    return f"{value:,.2f}%"


def fmt_int(value: int | float | None) -> str:
    if value is None:
        return "n/a"
    return f"{int(value):,}"


def fmt_age(hours: float | None) -> str:
    if hours is None:
        return "n/a"
    if hours < 1:
        return f"{hours * 60:.0f}m"
    if hours < 48:
        return f"{hours:.1f}h"
    return f"{hours / 24:.1f}d"
