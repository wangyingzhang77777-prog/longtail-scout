"""LongTail Scout CLI.

Examples:
    python3 -m longtail_scout dd BONK --html reports/bonk.html
    python3 -m longtail_scout dd DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263
    python3 -m longtail_scout scout --min-liquidity 10000 --save
    python3 -m longtail_scout wallet <solana-wallet-address> --html reports/wallet.html
    python3 -m longtail_scout brief --html reports/brief.html
    python3 -m longtail_scout doctor

Configuration (environment):
    COINGECKO_API_KEY   CoinGecko API key (Analyst plan recommended)
    COINGECKO_PLAN      "pro" (Analyst/Lite/Pro) or "demo"; default "pro"
    SOLANA_RPC_URL      read-only Solana RPC endpoint override

Without a key the agent runs in a clearly labeled public dev mode
(CoinGecko classic API + public GeckoTerminal mirror of CoinGecko onchain
data). Set the key to use the CoinGecko API directly and unlock Analyst
endpoints (megafilter, top holders, wallet balances).
"""

from __future__ import annotations

import argparse
import os
import sys

from . import __version__
from .cg_client import CoinGeckoClient
from .dd import build_dd_report
from .report import render_html, render_json, render_text
from .scout import ScoutRules, build_brief_report, build_scout_report
from .solana_rpc import DEFAULT_RPC_URL, SolanaRpc
from .transport import FixtureTransport, LiveTransport, TransportError
from .wallet import analyze_wallet

BONK = "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263"


def make_client(args) -> tuple[CoinGeckoClient, str]:
    """Return (client, mode label)."""
    if getattr(args, "fixtures", None):
        return CoinGeckoClient(FixtureTransport(args.fixtures)), f"fixtures ({args.fixtures})"
    api_key = os.environ.get("COINGECKO_API_KEY", "").strip()
    plan = getattr(args, "plan", None) or os.environ.get("COINGECKO_PLAN", "").strip().lower()
    if getattr(args, "public", False) or not api_key:
        return CoinGeckoClient(LiveTransport("public")), "public dev mode (no API key)"
    if plan not in ("pro", "demo"):
        plan = "pro"
    return CoinGeckoClient(LiveTransport(plan, api_key)), f"CoinGecko API ({plan} plan)"


def make_rpc(args) -> SolanaRpc | None:
    if getattr(args, "no_rpc", False) or getattr(args, "fixtures", None):
        return None
    url = getattr(args, "rpc_url", None) or os.environ.get("SOLANA_RPC_URL") or DEFAULT_RPC_URL
    return SolanaRpc(url)


def emit(report, args) -> int:
    text = render_text(report)
    if getattr(args, "out", None):
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(text + "\n")
        print(f"text report written to {args.out}")
    else:
        print(text)
    if getattr(args, "html", None):
        with open(args.html, "w", encoding="utf-8") as f:
            f.write(render_html(report))
        print(f"HTML report written to {args.html}")
    if getattr(args, "json", None):
        with open(args.json, "w", encoding="utf-8") as f:
            f.write(render_json(report))
        print(f"JSON report written to {args.json}")
    return 0


def _rules_from_args(args) -> ScoutRules:
    rules = ScoutRules.from_json(args.rules) if getattr(args, "rules", None) else ScoutRules()
    if getattr(args, "min_liquidity", None) is not None:
        rules.min_liquidity_usd = args.min_liquidity
    if getattr(args, "min_volume", None) is not None:
        rules.min_volume_24h_usd = args.min_volume
    if getattr(args, "max_age_hours", None) is not None:
        rules.max_pool_age_hours = args.max_age_hours
    if getattr(args, "max_top10", None) is not None:
        rules.max_top10_pct = args.max_top10
    if getattr(args, "min_gt", None) is not None:
        rules.min_gt_score = args.min_gt
    if getattr(args, "require_mint_renounced", False):
        rules.require_mint_renounced = True
    return rules


def cmd_doctor(args) -> int:
    client, mode = make_client(args)
    print(f"LongTail Scout {__version__}")
    print(f"Data mode: {mode}")
    print(f"COINGECKO_API_KEY set: {'yes' if os.environ.get('COINGECKO_API_KEY') else 'no'}")
    try:
        payload, source = client.transport.get("/ping")
        print(f"CoinGecko ping: OK ({payload.get('gecko_says', 'ok')}) [{source.provider}]")
    except TransportError as e:
        print(f"CoinGecko ping: FAILED ({e})")
        return 1
    try:
        token, _ = client.token_snapshot(BONK, with_ohlcv=False)
        print(
            f"Onchain token check: BONK price={token.price_usd}, "
            f"GT Score={token.gt_score}, holders={token.holders_count} "
            f"[{token.sources['info'].provider}]"
        )
    except TransportError as e:
        print(f"Onchain token check: FAILED ({e})")
        return 1
    try:
        client.megafilter()
        print("Megafilter (Analyst+): available")
    except Exception as e:  # noqa: BLE001 - doctor reports any failure mode
        print(f"Megafilter (Analyst+): not available ({e})")
    rpc = make_rpc(args)
    if rpc is not None:
        try:
            parsed, _ = rpc.mint_authorities(BONK)
            print(f"Solana RPC: OK (BONK mint authority: {parsed['mint_authority'] or 'renounced'})")
        except Exception as e:  # noqa: BLE001
            print(f"Solana RPC: unavailable ({e}) — RPC verification will degrade gracefully")
    print("Doctor finished.")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="longtail-scout",
        description="Solana long-tail token due-diligence & new-pool radar agent (CoinGecko API).",
    )
    parser.add_argument("--version", action="version", version=f"LongTail Scout {__version__}")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--html", metavar="PATH", help="also write a standalone HTML report")
    common.add_argument("--json", metavar="PATH", help="also write a JSON report")
    common.add_argument("--out", metavar="PATH", help="write text report to file instead of stdout")
    common.add_argument("--public", action="store_true", help="force public dev mode (ignore API key)")
    common.add_argument("--fixtures", metavar="DIR", help="replay recorded API responses from DIR")
    common.add_argument("--plan", choices=["pro", "demo"], help="CoinGecko plan for the API key")
    common.add_argument("--rpc-url", metavar="URL", help="Solana RPC endpoint override")
    common.add_argument("--no-rpc", action="store_true", help="disable Solana RPC verification/fallback")

    sub = parser.add_subparsers(dest="command", required=True)

    p_dd = sub.add_parser("dd", parents=[common], help="due-diligence memo for a token")
    p_dd.add_argument("query", help="token address, ticker, or name (e.g. BONK)")

    p_scout = sub.add_parser("scout", parents=[common], help="screen new Solana pools")
    p_scout.add_argument("--rules", metavar="PATH", help="JSON file with screening rules")
    p_scout.add_argument("--min-liquidity", type=float)
    p_scout.add_argument("--min-volume", type=float)
    p_scout.add_argument("--max-age-hours", type=float)
    p_scout.add_argument("--max-top10", type=float)
    p_scout.add_argument("--min-gt", type=float)
    p_scout.add_argument("--require-mint-renounced", action="store_true")
    p_scout.add_argument("--pages", type=int, default=2, help="new-pools pages to scan (fallback mode)")
    p_scout.add_argument("--save", action="store_true", help="save watchlist for brief rechecks")

    p_wallet = sub.add_parser("wallet", parents=[common], help="analyze a wallet's long-tail exposure")
    p_wallet.add_argument("address", help="Solana wallet address")

    p_brief = sub.add_parser("brief", parents=[common], help="daily brief: market context + scout + recheck")
    p_brief.add_argument("--rules", metavar="PATH", help="JSON file with screening rules")
    p_brief.add_argument("--min-liquidity", type=float)
    p_brief.add_argument("--min-volume", type=float)
    p_brief.add_argument("--max-age-hours", type=float)
    p_brief.add_argument("--max-top10", type=float)
    p_brief.add_argument("--min-gt", type=float)
    p_brief.add_argument("--require-mint-renounced", action="store_true")

    sub.add_parser("doctor", parents=[common], help="check API connectivity and plan features")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "doctor":
            return cmd_doctor(args)
        client, mode = make_client(args)
        rpc = make_rpc(args)
        if args.command == "dd":
            report = build_dd_report(client, args.query, rpc=rpc, verify_rpc=rpc is not None)
        elif args.command == "scout":
            report = build_scout_report(
                client, _rules_from_args(args), pages=args.pages, save=args.save
            )
        elif args.command == "wallet":
            report = analyze_wallet(client, args.address, rpc=rpc)
        elif args.command == "brief":
            report = build_brief_report(client, _rules_from_args(args))
        else:  # pragma: no cover
            parser.error(f"unknown command {args.command}")
            return 2
        report.subtitle = (report.subtitle + f" · mode: {mode}").strip(" ·")
        return emit(report, args)
    except TransportError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
