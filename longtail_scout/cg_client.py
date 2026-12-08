"""CoinGecko API client: endpoint methods + JSON:API parsing into models.

Canonical paths follow the CoinGecko Pro API (base
``https://pro-api.coingecko.com/api/v3``, header ``x-cg-pro-api-key``).
Network ID for Solana onchain paths is ``solana``.

Endpoints used (verified against docs.coingecko.com, Dec 2026):
- GET /onchain/networks/solana/tokens/{address}?include=top_pools
- GET /onchain/networks/solana/tokens/{address}/info
- GET /onchain/networks/solana/tokens/{address}/pools
- GET /onchain/networks/solana/tokens/{address}/top_holders        (Analyst+)
- GET /onchain/networks/solana/tokens/multi/{addresses}
- GET /onchain/networks/solana/pools/{pool}/ohlcv/{timeframe}
- GET /onchain/networks/solana/new_pools
- GET /onchain/networks/solana/trending_pools
- GET /onchain/pools/megafilter                                     (Analyst+)
- GET /onchain/search/pools
- GET /onchain/wallets/{address}/balances?networks=solana           (Analyst+)
- GET /coins/{id} , GET /coins/categories , GET /coins/markets
- GET /simple/price
"""

from __future__ import annotations

import re

from .models import (
    Candle,
    Holding,
    PoolSnapshot,
    PriceAction,
    Source,
    TokenSnapshot,
)
from .transport import EndpointUnavailable, TransportError

NETWORK = "solana"
BASE58_RE = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{32,44}$")


def _f(value) -> float | None:
    """Parse a float from API values (often strings, sometimes null)."""
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _i(value) -> int | None:
    f = _f(value)
    return int(f) if f is not None else None


def _strip_network_prefix(resource_id: str) -> str:
    """JSON:API ids look like 'solana_<address>'."""
    return resource_id.split("_", 1)[1] if "_" in resource_id else resource_id


def parse_pool(attrs: dict, relationships: dict | None = None) -> PoolSnapshot:
    rel = relationships or {}

    def rel_addr(key: str) -> str:
        data = (rel.get(key) or {}).get("data") or {}
        return _strip_network_prefix(data.get("id", "")) if data.get("id") else ""

    dex_data = (rel.get("dex") or {}).get("data") or {}
    return PoolSnapshot(
        address=attrs.get("address", ""),
        name=attrs.get("name", ""),
        dex_id=dex_data.get("id", ""),
        base_token_address=rel_addr("base_token"),
        quote_token_address=rel_addr("quote_token"),
        created_at=attrs.get("pool_created_at", "") or "",
        reserve_usd=_f(attrs.get("reserve_in_usd")),
        fdv_usd=_f(attrs.get("fdv_usd")),
        market_cap_usd=_f(attrs.get("market_cap_usd")),
        base_price_usd=_f(attrs.get("base_token_price_usd")),
        volume_usd={k: _f(v) for k, v in (attrs.get("volume_usd") or {}).items()},
        price_change_pct={
            k: _f(v) for k, v in (attrs.get("price_change_percentage") or {}).items()
        },
        transactions=attrs.get("transactions") or {},
    )


def parse_token_market(attrs: dict) -> TokenSnapshot:
    volume = attrs.get("volume_usd") or {}
    return TokenSnapshot(
        address=attrs.get("address", ""),
        name=attrs.get("name", ""),
        symbol=attrs.get("symbol", ""),
        decimals=_i(attrs.get("decimals")),
        coingecko_coin_id=attrs.get("coingecko_coin_id"),
        image_url=attrs.get("image_url", "") or "",
        price_usd=_f(attrs.get("price_usd")),
        fdv_usd=_f(attrs.get("fdv_usd")),
        market_cap_usd=_f(attrs.get("market_cap_usd")),
        total_liquidity_usd=_f(attrs.get("total_reserve_in_usd")),
        volume_24h_usd=_f(volume.get("h24")),
    )


def merge_token_info(token: TokenSnapshot, attrs: dict) -> TokenSnapshot:
    """Merge /tokens/{address}/info attributes into a snapshot (in place)."""
    token.name = attrs.get("name") or token.name
    token.symbol = attrs.get("symbol") or token.symbol
    token.decimals = _i(attrs.get("decimals")) if attrs.get("decimals") is not None else token.decimals
    token.coingecko_coin_id = attrs.get("coingecko_coin_id") or token.coingecko_coin_id
    token.image_url = attrs.get("image_url") or token.image_url
    token.gt_score = _f(attrs.get("gt_score"))
    token.gt_verified = attrs.get("gt_verified")
    token.mint_authority = attrs.get("mint_authority")
    token.freeze_authority = attrs.get("freeze_authority")
    token.is_honeypot = attrs.get("is_honeypot")
    token.developer_holding_pct = _f(attrs.get("developer_holding_percentage"))
    token.categories = attrs.get("categories") or []
    holders = attrs.get("holders") or {}
    token.holders_count = _i(holders.get("count"))
    dist = holders.get("distribution_percentage") or {}
    token.holder_distribution = {k: _f(v) for k, v in dist.items()}
    token.top10_pct = _f(dist.get("top_10"))
    return token


def parse_ohlcv(payload: dict, timeframe: str = "hour") -> PriceAction:
    rows = (payload.get("data", {}).get("attributes", {}) or {}).get("ohlcv_list") or []
    candles = []
    for row in rows:
        if len(row) >= 6:
            candles.append(
                Candle(
                    ts=int(row[0]),
                    open=float(row[1]),
                    high=float(row[2]),
                    low=float(row[3]),
                    close=float(row[4]),
                    volume=float(row[5]),
                )
            )
    candles.sort(key=lambda c: c.ts)
    return PriceAction(candles=candles, timeframe=timeframe)


class CoinGeckoClient:
    def __init__(self, transport):
        self.transport = transport
        self._categories_cache: list | None = None

    # -- tokens ------------------------------------------------------------
    def token_snapshot(
        self, address: str, *, with_info: bool = True, with_ohlcv: bool = True
    ) -> tuple[TokenSnapshot, PriceAction | None]:
        path = f"/onchain/networks/{NETWORK}/tokens/{address}"
        payload, source = self.transport.get(path, {"include": "top_pools"})
        token = parse_token_market(payload["data"]["attributes"])
        token.sources["market"] = source
        included = payload.get("included") or []
        token.top_pools = [
            parse_pool(item["attributes"], item.get("relationships"))
            for item in included
            if item.get("type") == "pool"
        ]
        if token.top_pools:
            token.price_change_pct = token.top_pools[0].price_change_pct
        if with_info:
            info, info_source = self.transport.get(f"{path}/info")
            merge_token_info(token, info["data"]["attributes"])
            token.sources["info"] = info_source
        price_action = None
        if with_ohlcv and token.top_pools:
            try:
                price_action = self.pool_ohlcv(token.top_pools[0].address, "hour", 24)
                token.sources["ohlcv"] = price_action_source(price_action)
            except TransportError:
                price_action = None
        return token, price_action

    def token_info_only(self, address: str) -> TokenSnapshot:
        path = f"/onchain/networks/{NETWORK}/tokens/{address}/info"
        payload, source = self.transport.get(path)
        token = TokenSnapshot(address=address)
        merge_token_info(token, payload["data"]["attributes"])
        token.sources["info"] = source
        return token

    def token_pools(self, address: str, page: int = 1) -> tuple[list[PoolSnapshot], Source]:
        path = f"/onchain/networks/{NETWORK}/tokens/{address}/pools"
        payload, source = self.transport.get(path, {"page": page})
        pools = [
            parse_pool(item["attributes"], item.get("relationships"))
            for item in payload.get("data", [])
        ]
        return pools, source

    def top_holders(self, address: str) -> tuple[list[dict], Source]:
        """Analyst+ endpoint. Raises EndpointUnavailable on lower plans."""
        path = f"/onchain/networks/{NETWORK}/tokens/{address}/top_holders"
        payload, source = self.transport.get(path)
        holders = []
        for item in payload.get("data", []):
            attrs = item.get("attributes", {})
            holders.append(
                {
                    "address": attrs.get("address", ""),
                    "percentage": _f(attrs.get("percentage")),
                    "value_usd": _f(attrs.get("value_usd")),
                }
            )
        return holders, source

    def multi_tokens(self, addresses: list[str]) -> tuple[dict[str, TokenSnapshot], Source]:
        """Batch token lookup; chunks into API-sized groups (30 public/demo, 50 pro).

        A failed batch is skipped (its tokens stay unpriced) rather than
        failing the whole lookup — important for wallets with thousands of
        token accounts on rate-limited public endpoints.
        """
        chunk_size = getattr(self.transport, "multi_chunk", 30)
        result: dict[str, TokenSnapshot] = {}
        source = None
        for start in range(0, len(addresses), chunk_size):
            chunk = addresses[start : start + chunk_size]
            joined = ",".join(chunk)
            path = f"/onchain/networks/{NETWORK}/tokens/multi/{joined}"
            try:
                payload, source = self.transport.get(path)
            except TransportError:
                continue
            for item in payload.get("data", []):
                token = parse_token_market(item["attributes"])
                token.sources["market"] = source
                result[token.address] = token
        if source is None:
            raise TransportError("multi-token pricing failed for every batch")
        return result, source

    # -- pools -------------------------------------------------------------
    def pool_ohlcv(self, pool: str, timeframe: str = "hour", limit: int = 24) -> PriceAction:
        path = f"/onchain/networks/{NETWORK}/pools/{pool}/ohlcv/{timeframe}"
        payload, source = self.transport.get(path, {"limit": limit})
        action = parse_ohlcv(payload, timeframe)
        action._source = source  # provenance for reports
        return action

    def _pools_from_payload(self, payload: dict) -> list[PoolSnapshot]:
        included_tokens = {}
        for item in payload.get("included") or []:
            if item.get("type") == "token":
                included_tokens[item["id"]] = item["attributes"]
        pools = []
        for item in payload.get("data", []):
            pool = parse_pool(item["attributes"], item.get("relationships"))
            base_id = ((item.get("relationships") or {}).get("base_token") or {}).get(
                "data", {}
            ).get("id", "")
            base_attrs = included_tokens.get(base_id)
            if base_attrs:
                pool._base_symbol = base_attrs.get("symbol", "")
                pool._base_name = base_attrs.get("name", "")
            pools.append(pool)
        return pools

    def new_pools(self, pages: int = 1) -> tuple[list[PoolSnapshot], Source]:
        path = f"/onchain/networks/{NETWORK}/new_pools"
        pools: list[PoolSnapshot] = []
        source = None
        for page in range(1, pages + 1):
            payload, source = self.transport.get(
                path, {"include": "base_token,dex", "page": page}
            )
            pools.extend(self._pools_from_payload(payload))
        return pools, source

    def trending_pools(self) -> tuple[list[PoolSnapshot], Source]:
        path = f"/onchain/networks/{NETWORK}/trending_pools"
        payload, source = self.transport.get(path, {"include": "base_token,dex"})
        return self._pools_from_payload(payload), source

    def megafilter(self, **filters) -> tuple[list[PoolSnapshot], Source]:
        """Analyst+ pool screening. Filters per CoinGecko docs, e.g.
        networks=solana, reserve_usd_min, volume_24h_usd_min,
        pool_age_max (hours), sort, checks=good_gt_score."""
        path = "/onchain/pools/megafilter"
        params = {"networks": NETWORK, "include": "base_token,dex", "page": 1}
        params.update({k: v for k, v in filters.items() if v is not None})
        payload, source = self.transport.get(path, params)
        return self._pools_from_payload(payload), source

    def search_pools(self, query: str) -> tuple[list[PoolSnapshot], Source]:
        path = "/onchain/search/pools"
        payload, source = self.transport.get(path, {"query": query, "network": NETWORK})
        return self._pools_from_payload(payload), source

    # -- resolution --------------------------------------------------------
    def resolve_token(self, query: str) -> tuple[str, list[dict]]:
        """Resolve a ticker/name/address to a token address.

        Resolution is verification-aware, not liquidity-only: look-alike
        scam tokens often fake deep pools (e.g. a "BonkUg9t…" mint with a
        $1.7M pool outranks real BONK pools by reserve). Candidates are
        ranked by exact symbol match, CoinGecko listing / GT verification,
        GT Score, then aggregate pool liquidity.
        """
        query = query.strip()
        if BASE58_RE.match(query):
            return query, []
        pools, _ = self.search_pools(query)
        by_token: dict[str, dict] = {}
        for pool in pools:
            addr = pool.base_token_address
            if not addr:
                continue
            entry = by_token.setdefault(
                addr,
                {
                    "address": addr,
                    "pool_name": pool.name,
                    "dex": pool.dex_id,
                    "reserve_usd": 0.0,
                    "symbol": getattr(pool, "_base_symbol", ""),
                    "verified": False,
                    "coingecko_coin_id": None,
                    "gt_score": None,
                },
            )
            entry["reserve_usd"] += pool.reserve_usd or 0
        if not by_token:
            raise TransportError(f"No Solana token found for query '{query}'.")

        candidates = sorted(by_token.values(), key=lambda c: c["reserve_usd"], reverse=True)
        # Enrich the most liquid candidates with token info for ranking.
        for candidate in candidates[:6]:
            try:
                info = self.token_info_only(candidate["address"])
                candidate["symbol"] = info.symbol or candidate["symbol"]
                candidate["verified"] = bool(info.gt_verified or info.coingecko_coin_id)
                candidate["coingecko_coin_id"] = info.coingecko_coin_id
                candidate["gt_score"] = info.gt_score
            except TransportError:
                continue

        def rank_key(c: dict):
            exact = (c["symbol"] or "").lower() == query.lower()
            return (
                1 if exact else 0,
                1 if c["verified"] else 0,
                c["gt_score"] or 0,
                c["reserve_usd"],
            )

        candidates.sort(key=rank_key, reverse=True)
        return candidates[0]["address"], candidates

    # -- classic API (comparables) -----------------------------------------
    def coin_categories(self, coin_id: str) -> tuple[list[str], Source]:
        path = f"/coins/{coin_id}"
        payload, source = self.transport.get(
            path,
            {
                "localization": "false",
                "tickers": "false",
                "market_data": "false",
                "community_data": "false",
                "developer_data": "false",
            },
        )
        return payload.get("categories") or [], source

    def category_id_by_name(self, name: str) -> str | None:
        if self._categories_cache is None:
            payload, _ = self.transport.get("/coins/categories")
            self._categories_cache = payload if isinstance(payload, list) else []
        for cat in self._categories_cache:
            if cat.get("name", "").lower() == name.lower():
                return cat.get("id")
        return None

    def category_markets(self, category_id: str, per_page: int = 10) -> tuple[list[dict], Source]:
        payload, source = self.transport.get(
            "/coins/markets",
            {
                "vs_currency": "usd",
                "category": category_id,
                "order": "market_cap_desc",
                "per_page": per_page,
                "page": 1,
            },
        )
        rows = []
        for coin in payload if isinstance(payload, list) else []:
            rows.append(
                {
                    "id": coin.get("id"),
                    "symbol": (coin.get("symbol") or "").upper(),
                    "name": coin.get("name"),
                    "price_usd": _f(coin.get("current_price")),
                    "market_cap_usd": _f(coin.get("market_cap")),
                    "volume_24h_usd": _f(coin.get("total_volume")),
                    "change_24h_pct": _f(coin.get("price_change_percentage_24h")),
                }
            )
        return rows, source

    def simple_price(self, coin_ids: list[str]) -> tuple[dict, Source]:
        payload, source = self.transport.get(
            "/simple/price",
            {"ids": ",".join(coin_ids), "vs_currencies": "usd", "include_24hr_change": "true"},
        )
        return payload, source

    # -- wallet ------------------------------------------------------------
    def wallet_balances(self, address: str) -> tuple[list[Holding], Source]:
        """Analyst+ endpoint: top holdings by value for a wallet."""
        path = f"/onchain/wallets/{address}/balances"
        payload, source = self.transport.get(path, {"networks": NETWORK})
        holdings = []
        for item in payload.get("data", []):
            attrs = item.get("attributes", {})
            holdings.append(
                Holding(
                    mint=attrs.get("token_address") or _strip_network_prefix(item.get("id", "")),
                    symbol=attrs.get("symbol", ""),
                    name=attrs.get("name", ""),
                    amount=_f(attrs.get("balance")) or 0.0,
                    price_usd=_f(attrs.get("price_usd")),
                    value_usd=_f(attrs.get("value_usd")),
                    change_24h_pct=_f(attrs.get("price_change_percentage_24h")),
                    liquidity_usd=_f(attrs.get("liquidity_usd")),
                )
            )
        return holdings, source


def price_action_source(action: PriceAction) -> Source:
    return getattr(action, "_source", Source("CoinGecko API", "GET pool OHLCV", ""))
