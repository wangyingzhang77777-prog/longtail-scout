"""HTTP transports for CoinGecko data.

Three live modes, selected by configuration:

- ``pro``    — CoinGecko Analyst/Lite/Pro key: ``pro-api.coingecko.com`` with
  the ``x-cg-pro-api-key`` header. Unlocks Analyst endpoints (megafilter,
  top holders, wallet balances).
- ``demo``   — CoinGecko Demo key: ``api.coingecko.com`` with the
  ``x-cg-demo-api-key`` header.
- ``public`` — Development fallback used when no key is configured. Onchain
  paths are served by CoinGecko's public GeckoTerminal mirror (same JSON:API
  schema, same underlying onchain dataset) and classic paths by the public
  CoinGecko API. Analyst-only endpoints raise :class:`EndpointUnavailable`
  so callers can fall back to equivalent logic. Every response is labeled
  with the provider that actually served it — reports never disguise a
  mirror response as a keyed CoinGecko response.

A fourth mode, :class:`FixtureTransport`, replays recorded real API
responses from disk (used by the test suite and ``--fixtures`` runs).
"""

from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request

from .models import Source, utcnow_iso

USER_AGENT = "LongTailScout/0.1 (CoinGecko Long Tail hackathon)"


class TransportError(Exception):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


class EndpointUnavailable(TransportError):
    """The endpoint is not available under the current plan/transport."""


# Endpoints that require an Analyst+ CoinGecko key (per CoinGecko docs).
ANALYST_ONLY_PATTERNS = (
    "/onchain/pools/megafilter",
    "/top_holders",
    "/holders_chart",
    "/top_traders",
    "/onchain/wallets/",
    "/wallets/",
)


def _is_analyst_only(path: str) -> bool:
    return any(p in path for p in ANALYST_ONLY_PATTERNS)


class LiveTransport:
    def __init__(self, plan: str = "public", api_key: str | None = None):
        if plan not in ("pro", "demo", "public"):
            raise ValueError(f"unknown plan: {plan}")
        self.plan = plan
        self.api_key = api_key or ""
        self._last_call = 0.0
        self.min_interval = 0.15 if plan == "pro" else 2.1
        self.multi_chunk = 50 if plan == "pro" else 30  # multi-token batch limit
        self.calls_made = 0

    # -- URL mapping -------------------------------------------------------
    def _resolve(self, path: str) -> tuple[str, str, dict]:
        """Return (base_url, actual_path, headers) for a canonical CG path."""
        if self.plan == "pro":
            return (
                "https://pro-api.coingecko.com/api/v3",
                path,
                {"x-cg-pro-api-key": self.api_key},
            )
        if self.plan == "demo":
            return (
                "https://api.coingecko.com/api/v3",
                path,
                {"x-cg-demo-api-key": self.api_key},
            )
        # public development mirror
        if _is_analyst_only(path):
            raise EndpointUnavailable(
                f"{path} requires a CoinGecko Analyst+ API key; "
                "set COINGECKO_API_KEY (and COINGECKO_PLAN=pro) to enable it."
            )
        if path.startswith("/onchain/"):
            # GeckoTerminal public API mirrors the onchain schema.
            return "https://api.geckoterminal.com/api/v2", path[len("/onchain"):], {}
        return "https://api.coingecko.com/api/v3", path, {}

    def _provider_label(self, path: str) -> str:
        if self.plan == "pro":
            return "CoinGecko API (Analyst plan)"
        if self.plan == "demo":
            return "CoinGecko API (Demo plan)"
        if path.startswith("/onchain/"):
            return "CoinGecko onchain data via public GeckoTerminal mirror (dev mode, no key)"
        return "CoinGecko API (public, no key)"

    # -- request -----------------------------------------------------------
    def get(self, path: str, params: dict | None = None) -> tuple[dict, Source]:
        base, actual_path, headers = self._resolve(path)
        url = base + actual_path
        if params:
            url += "?" + urllib.parse.urlencode(params)
        headers = {"Accept": "application/json", "User-Agent": USER_AGENT, **headers}

        last_error: Exception | None = None
        for attempt in range(5):
            wait = self.min_interval - (time.monotonic() - self._last_call)
            if wait > 0:
                time.sleep(wait)
            req = urllib.request.Request(url, headers=headers)
            try:
                self._last_call = time.monotonic()
                with urllib.request.urlopen(req, timeout=45) as resp:
                    body = resp.read().decode("utf-8")
                    status = resp.status
                self.calls_made += 1
                source = Source(
                    provider=self._provider_label(path),
                    endpoint=f"GET {path}",
                    fetched_at=utcnow_iso(),
                )
                return json.loads(body), source
            except urllib.error.HTTPError as e:
                last_error = e
                if e.code == 429 or e.code >= 500:
                    time.sleep(min(30, 2 ** attempt * 2))
                    continue
                if e.code in (401, 403):
                    raise TransportError(
                        f"CoinGecko rejected the request (HTTP {e.code}) for {path}. "
                        "Check COINGECKO_API_KEY / COINGECKO_PLAN.",
                        status=e.code,
                    ) from e
                raise TransportError(f"HTTP {e.code} for {path}", status=e.code) from e
            except (urllib.error.URLError, TimeoutError) as e:
                last_error = e
                time.sleep(min(30, 2 ** attempt * 2))
        raise TransportError(f"Request failed after retries: {path} ({last_error})")


class FixtureTransport:
    """Replay recorded real API responses from a fixtures directory.

    The directory contains ``manifest.json`` with routes mapping canonical
    CoinGecko paths (regex) to recorded response files, each with its real
    capture timestamp and source URL.
    """

    def __init__(self, fixtures_dir: str):
        self.dir = fixtures_dir
        manifest_path = os.path.join(fixtures_dir, "manifest.json")
        with open(manifest_path, encoding="utf-8") as f:
            self.manifest = json.load(f)
        self.routes = [
            (re.compile(r["match"]), r) for r in self.manifest.get("routes", [])
        ]
        self.calls_made = 0

    def get(self, path: str, params: dict | None = None) -> tuple[dict, Source]:
        for pattern, route in self.routes:
            if pattern.search(path):
                file_path = os.path.join(self.dir, route["file"])
                with open(file_path, encoding="utf-8") as f:
                    payload = json.load(f)
                self.calls_made += 1
                source = Source(
                    provider="Recorded fixture (real API response)",
                    endpoint=f"GET {path}",
                    fetched_at=route.get("fetched_at", "unknown"),
                    note=f"recorded from {route.get('source_url', 'CoinGecko API')}",
                )
                return payload, source
        raise EndpointUnavailable(
            f"No recorded fixture matches {path}. Record one with a live key "
            "or run without --fixtures."
        )
