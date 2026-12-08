"""Read-only Solana JSON-RPC access.

Used for two things, both read-only (no signing, no transactions):

1. Independent verification of SPL mint/freeze authorities straight from
   the mint account, cross-checked against CoinGecko token info.
2. Wallet token-account listing as a fallback when the CoinGecko wallet
   balances endpoint (Analyst+) is unavailable.

Public RPC endpoints are heavily rate-limited; every call retries with
backoff and callers must tolerate ``RpcUnavailable``.
"""

from __future__ import annotations

import base64
import json
import time
import urllib.error
import urllib.request

from .models import Holding, Source, utcnow_iso

TOKEN_PROGRAM = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"
TOKEN_2022_PROGRAM = "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"
DEFAULT_RPC_URL = "https://api.mainnet-beta.solana.com"

_B58_ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


def b58encode(data: bytes) -> str:
    """Base58-encode bytes (Bitcoin/Solana alphabet)."""
    if not data:
        return ""
    zeros = 0
    for b in data:
        if b == 0:
            zeros += 1
        else:
            break
    n = int.from_bytes(data, "big")
    chars = []
    while n > 0:
        n, rem = divmod(n, 58)
        chars.append(_B58_ALPHABET[rem])
    return "1" * zeros + "".join(reversed(chars))


class RpcUnavailable(Exception):
    pass


def parse_mint_account(data: bytes) -> dict:
    """Parse an SPL Mint account (82 bytes).

    Layout: mint_authority COption<Pubkey> (u32 tag + 32 bytes),
    supply u64, decimals u8, is_initialized bool,
    freeze_authority COption<Pubkey> (u32 tag + 32 bytes).
    """
    if len(data) < 82:
        raise ValueError(f"mint account too short: {len(data)} bytes")

    def coption(offset: int) -> str | None:
        tag = int.from_bytes(data[offset : offset + 4], "little")
        if tag == 0:
            return None
        return b58encode(data[offset + 4 : offset + 36])

    return {
        "mint_authority": coption(0),
        "supply_raw": int.from_bytes(data[36:44], "little"),
        "decimals": data[44],
        "is_initialized": bool(data[45]),
        "freeze_authority": coption(46),
    }


class SolanaRpc:
    def __init__(self, url: str = DEFAULT_RPC_URL, retries: int = 4):
        self.url = url
        self.retries = retries
        self._last_call = 0.0
        self.min_interval = 1.0

    def _call(self, method: str, params: list):
        body = json.dumps(
            {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
        ).encode()
        last_error: Exception | None = None
        for attempt in range(self.retries):
            wait = self.min_interval - (time.monotonic() - self._last_call)
            if wait > 0:
                time.sleep(wait)
            req = urllib.request.Request(
                self.url,
                data=body,
                headers={"Content-Type": "application/json", "User-Agent": "LongTailScout/0.1"},
            )
            try:
                self._last_call = time.monotonic()
                with urllib.request.urlopen(req, timeout=60) as resp:
                    payload = json.loads(resp.read().decode())
                if "error" in payload:
                    raise RpcUnavailable(f"RPC error: {payload['error']}")
                return payload.get("result")
            except urllib.error.HTTPError as e:
                last_error = e
                if e.code == 429 or e.code >= 500:
                    time.sleep(min(40, 3 * (attempt + 1) ** 2))
                    continue
                raise RpcUnavailable(f"RPC HTTP {e.code}") from e
            except (urllib.error.URLError, TimeoutError) as e:
                last_error = e
                time.sleep(min(40, 3 * (attempt + 1) ** 2))
        raise RpcUnavailable(f"Solana RPC unreachable after retries ({last_error})")

    def source(self, method: str) -> Source:
        return Source(
            provider="Solana JSON-RPC (read-only)",
            endpoint=f"{method} via {self.url}",
            fetched_at=utcnow_iso(),
        )

    def mint_authorities(self, mint: str) -> tuple[dict, Source]:
        result = self._call(
            "getAccountInfo", [mint, {"encoding": "base64", "commitment": "confirmed"}]
        )
        value = (result or {}).get("value")
        if not value:
            raise RpcUnavailable(f"mint account {mint} not found")
        data = base64.b64decode(value["data"][0])
        parsed = parse_mint_account(data)
        parsed["owner_program"] = value.get("owner")
        return parsed, self.source("getAccountInfo")

    def wallet_holdings(self, wallet: str) -> tuple[list[Holding], float, Source]:
        """Return (token holdings without prices, SOL balance, source)."""
        holdings: list[Holding] = []
        for program in (TOKEN_PROGRAM, TOKEN_2022_PROGRAM):
            result = self._call(
                "getTokenAccountsByOwner",
                [
                    wallet,
                    {"programId": program},
                    {"encoding": "jsonParsed", "commitment": "confirmed"},
                ],
            )
            for entry in (result or {}).get("value", []):
                info = entry["account"]["data"]["parsed"]["info"]
                amount = info.get("tokenAmount", {})
                ui = amount.get("uiAmount")
                if ui:
                    holdings.append(
                        Holding(mint=info.get("mint", ""), amount=float(ui))
                    )
        balance = self._call("getBalance", [wallet, {"commitment": "confirmed"}])
        sol = (balance or {}).get("value", 0) / 1e9
        return holdings, sol, self.source("getTokenAccountsByOwner + getBalance")
