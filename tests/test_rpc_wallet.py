"""Solana RPC parsing tests (SPL mint layout, base58) + wallet math."""

import os
import unittest

from longtail_scout.cg_client import CoinGeckoClient
from longtail_scout.models import Holding, Source
from longtail_scout.solana_rpc import b58encode, parse_mint_account
from longtail_scout.transport import FixtureTransport
from longtail_scout.wallet import MAJOR_MINTS, analyze_wallet

FIXTURES = os.path.join(os.path.dirname(__file__), "..", "fixtures")
BONK = "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263"
WIF = "EKpQGSJtjMFqKZ9KQanSqYXRcF8fBopzLHYxdM65zcjm"


class TestMintParsing(unittest.TestCase):
    def test_b58encode_known_vectors(self):
        self.assertEqual(b58encode(b"\x00" * 32), "1" * 32)
        self.assertEqual(b58encode(b"hello world"), "StV1DL6CwTryKyV")

    def _mint_bytes(self, mint_auth: bytes | None, freeze_auth: bytes | None) -> bytes:
        data = bytearray(82)
        if mint_auth is not None:
            data[0:4] = (1).to_bytes(4, "little")
            data[4:36] = mint_auth
        data[36:44] = (1_000_000).to_bytes(8, "little")
        data[44] = 6
        data[45] = 1
        if freeze_auth is not None:
            data[46:50] = (1).to_bytes(4, "little")
            data[50:82] = freeze_auth
        return bytes(data)

    def test_renounced_authorities(self):
        parsed = parse_mint_account(self._mint_bytes(None, None))
        self.assertIsNone(parsed["mint_authority"])
        self.assertIsNone(parsed["freeze_authority"])
        self.assertEqual(parsed["decimals"], 6)
        self.assertEqual(parsed["supply_raw"], 1_000_000)

    def test_active_authorities(self):
        auth = bytes(range(32))
        parsed = parse_mint_account(self._mint_bytes(auth, auth))
        self.assertEqual(parsed["mint_authority"], b58encode(auth))
        self.assertEqual(parsed["freeze_authority"], b58encode(auth))


class StubRpc:
    """RPC stub returning fixed holdings (test data, not real wallet data)."""

    def wallet_holdings(self, wallet: str):
        holdings = [
            Holding(mint=BONK, amount=10_000_000),  # ~$19 at fixture price
            Holding(mint=WIF, amount=50),  # ~$6 at fixture price
            Holding(mint="EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v", amount=100),
            Holding(mint="UnknownMint111111111111111111111111111111", amount=5),
        ]
        source = Source("Stub RPC (test)", "getTokenAccountsByOwner", "2026-12-08T00:00:00Z")
        return holdings, 2.5, source


class TestWalletMath(unittest.TestCase):
    def test_major_classification(self):
        self.assertIn("EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v", MAJOR_MINTS)
        self.assertNotIn(BONK, MAJOR_MINTS)

    def test_wallet_report_with_stub_rpc(self):
        client = CoinGeckoClient(FixtureTransport(FIXTURES))
        report = analyze_wallet(client, "TestWallet1111111111111111111111111111111", rpc=StubRpc())
        from longtail_scout.report import render_text

        text = render_text(report)
        self.assertIn("Exposure summary", text)
        self.assertIn("Long-tail exposure", text)
        # unknown mint has no fixture price -> unpriced section
        self.assertIn("Unpriced tokens", text)
        # BONK/WIF priced from recorded multi-token fixture
        self.assertIn("Bonk", text)


if __name__ == "__main__":
    unittest.main()
