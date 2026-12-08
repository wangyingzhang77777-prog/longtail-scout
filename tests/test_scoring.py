"""Scoring engine unit tests (pure logic, synthetic inputs)."""

import unittest

from longtail_scout.models import Candle, PoolSnapshot, PriceAction, TokenSnapshot
from longtail_scout.scoring import score_token


def healthy_token() -> TokenSnapshot:
    pool = PoolSnapshot(
        address="pool1",
        name="SAFE / SOL",
        dex_id="raydium",
        created_at="2025-01-01T00:00:00Z",
        reserve_usd=2_000_000,
        volume_usd={"h24": 500_000},
        transactions={"h24": {"buys": 500, "sells": 520}},
    )
    return TokenSnapshot(
        address="SafeMint1111111111111111111111111111111111",
        symbol="SAFE",
        price_usd=1.0,
        total_liquidity_usd=2_000_000,
        volume_24h_usd=500_000,
        gt_score=90,
        mint_authority="no",
        freeze_authority="no",
        holders_count=50_000,
        top10_pct=12.0,
        top_pools=[pool],
    )


def rug_token() -> TokenSnapshot:
    pool = PoolSnapshot(
        address="pool2",
        name="RUG / SOL",
        dex_id="pump-fun",
        created_at="2026-12-08T06:00:00Z",
        reserve_usd=800,
        volume_usd={"h24": 40_000},
        transactions={"h24": {"buys": 300, "sells": 20}},
    )
    return TokenSnapshot(
        address="RugMint11111111111111111111111111111111111",
        symbol="RUG",
        price_usd=0.001,
        total_liquidity_usd=800,
        volume_24h_usd=40_000,
        gt_score=12,
        mint_authority="SomeAuthority111111111111111111111111111",
        freeze_authority="SomeAuthority111111111111111111111111111",
        holders_count=140,
        top10_pct=86.0,
        developer_holding_pct=22.0,
        top_pools=[pool],
    )


def calm_action() -> PriceAction:
    return PriceAction(
        candles=[
            Candle(ts=1, open=1.0, high=1.05, low=0.98, close=1.02, volume=100),
            Candle(ts=2, open=1.02, high=1.04, low=1.0, close=1.01, volume=90),
        ]
    )


def crashed_action() -> PriceAction:
    return PriceAction(
        candles=[
            Candle(ts=1, open=1.0, high=2.0, low=0.9, close=1.8, volume=500),
            Candle(ts=2, open=1.8, high=1.9, low=0.3, close=0.4, volume=900),
        ]
    )


class TestScoring(unittest.TestCase):
    def test_healthy_token_scores_high(self):
        card = score_token(healthy_token(), calm_action())
        self.assertGreaterEqual(card.total, 75)
        self.assertEqual(card.band, "Lower risk")
        self.assertEqual(card.flags, [])
        self.assertEqual(card.coverage, "9/9 factors scored")

    def test_rug_token_scores_low_with_flags(self):
        card = score_token(rug_token(), crashed_action())
        self.assertLess(card.total, 35)
        self.assertEqual(card.band, "Extreme caution")
        for flag in (
            "MINT_ACTIVE",
            "FREEZE_ACTIVE",
            "THIN_LIQUIDITY",
            "CONCENTRATED_TOP10",
            "WASH_RISK",
            "CRASH_24H",
            "DEV_HOLDING_HIGH",
            "LOW_GT_SCORE",
        ):
            self.assertIn(flag, card.flags)

    def test_missing_data_renormalizes(self):
        token = healthy_token()
        token.gt_score = None
        token.top10_pct = None
        card = score_token(token, None)
        self.assertEqual(card.coverage, "6/9 factors scored")
        # Remaining factors are all strong, so renormalized score stays high.
        self.assertGreaterEqual(card.total, 75)

    def test_every_factor_has_evidence(self):
        card = score_token(healthy_token(), calm_action())
        for factor in card.factors:
            self.assertTrue(factor.evidence.strip(), factor.name)
            self.assertLessEqual(factor.points, factor.max_points)

    def test_honeypot_forces_extreme_caution(self):
        token = healthy_token()
        token.is_honeypot = "yes"
        card = score_token(token, calm_action())
        self.assertIn("HONEYPOT", card.flags)
        self.assertEqual(card.band, "Extreme caution")

    def test_liquidity_tiers(self):
        token = healthy_token()
        token.total_liquidity_usd = 9_999
        card = score_token(token, calm_action())
        liq = next(f for f in card.factors if f.name == "Liquidity depth")
        self.assertEqual(liq.points, 3)
        self.assertEqual(liq.flag, "THIN_LIQUIDITY")


if __name__ == "__main__":
    unittest.main()
