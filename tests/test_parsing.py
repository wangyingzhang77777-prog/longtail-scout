"""Parsing + end-to-end tests over recorded real API responses (fixtures/)."""

import os
import unittest

from longtail_scout.cg_client import CoinGeckoClient
from longtail_scout.dd import build_dd_report
from longtail_scout.report import render_html, render_json, render_text
from longtail_scout.scout import ScoutRules, build_scout_report
from longtail_scout.transport import FixtureTransport

FIXTURES = os.path.join(os.path.dirname(__file__), "..", "fixtures")
BONK = "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263"


def fixture_client() -> CoinGeckoClient:
    return CoinGeckoClient(FixtureTransport(FIXTURES))


class TestParsing(unittest.TestCase):
    def test_token_snapshot_from_fixtures(self):
        token, action = fixture_client().token_snapshot(BONK)
        self.assertEqual(token.symbol, "Bonk")
        self.assertEqual(token.coingecko_coin_id, "bonk")
        self.assertIsNotNone(token.price_usd)
        self.assertGreater(token.total_liquidity_usd, 0)
        self.assertEqual(token.mint_authority, "no")
        self.assertTrue(token.mint_renounced)
        self.assertIsNotNone(token.holders_count)
        self.assertIsNotNone(token.top10_pct)
        self.assertTrue(token.top_pools)
        self.assertIsNotNone(action)
        self.assertGreaterEqual(len(action.candles), 20)
        # provenance attached
        self.assertIn("market", token.sources)
        self.assertIn("info", token.sources)

    def test_resolve_ticker(self):
        address, candidates = fixture_client().resolve_token("BONK")
        self.assertEqual(address, BONK)
        self.assertGreaterEqual(len(candidates), 1)

    def test_resolve_address_passthrough(self):
        address, candidates = fixture_client().resolve_token(BONK)
        self.assertEqual(address, BONK)
        self.assertEqual(candidates, [])

    def test_new_pools_parse(self):
        pools, _ = fixture_client().new_pools(pages=1)
        self.assertEqual(len(pools), 20)
        first = pools[0]
        self.assertTrue(first.base_token_address)
        self.assertIsNotNone(first.reserve_usd)
        self.assertTrue(first.created_at)


class TestReports(unittest.TestCase):
    def test_dd_report_renders_all_formats(self):
        report = build_dd_report(fixture_client(), "BONK", rpc=None, verify_rpc=False)
        text = render_text(report)
        self.assertIn("Due-diligence memo", text)
        self.assertIn("Safety score:", text)
        self.assertIn("Sources", text)
        self.assertIn("Recorded fixture", text)
        html = render_html(report)
        self.assertIn("<svg", html)  # sparkline
        self.assertIn("CoinGecko", html)
        payload = render_json(report)
        self.assertIn('"sources"', payload)

    def test_dd_report_has_comparables(self):
        report = build_dd_report(fixture_client(), BONK, rpc=None, verify_rpc=False)
        headings = [s.heading for s in report.sections]
        self.assertIn("Comparables", headings)

    def test_scout_report_runs_on_fixtures(self):
        rules = ScoutRules(min_liquidity_usd=1000, min_volume_24h_usd=100, max_pool_age_hours=10_000)
        report = build_scout_report(fixture_client(), rules, pages=1)
        text = render_text(report)
        self.assertIn("Screening rules", text)
        self.assertIn("Watchlist", text)


if __name__ == "__main__":
    unittest.main()
