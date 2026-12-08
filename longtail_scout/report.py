"""Report model + renderers (terminal text, standalone HTML, JSON).

Reports are built from sections of typed blocks. Every figure can carry a
source reference like ``[S2]``; the registry maps refs to full provenance
(provider, endpoint, fetch timestamp) rendered as footnotes.
"""

from __future__ import annotations

import html
import json
from dataclasses import asdict, dataclass, field, is_dataclass

from .models import Candle, ScoreCard, Source, utcnow_iso
from .scoring import FLAG_DESCRIPTIONS


@dataclass
class Para:
    text: str


@dataclass
class Bullets:
    items: list


@dataclass
class KV:
    pairs: list  # list[tuple[str, str]] or list[tuple[str, str, str]] with source ref


@dataclass
class Table:
    headers: list
    rows: list  # list[list[str]]
    caption: str = ""


@dataclass
class ScoreBlock:
    card: ScoreCard


@dataclass
class Spark:
    candles: list  # list[Candle]
    caption: str = ""


@dataclass
class Section:
    heading: str
    blocks: list = field(default_factory=list)


@dataclass
class Report:
    title: str
    subtitle: str = ""
    sections: list = field(default_factory=list)
    generated_at: str = field(default_factory=utcnow_iso)
    _sources: list = field(default_factory=list)
    _source_refs: dict = field(default_factory=dict)

    def add_source(self, source: Source | None) -> str:
        """Register a source and return its footnote ref, e.g. 'S2'."""
        if source is None:
            return ""
        key = (source.provider, source.endpoint, source.fetched_at)
        if key in self._source_refs:
            return self._source_refs[key]
        ref = f"S{len(self._sources) + 1}"
        self._sources.append(source)
        self._source_refs[key] = ref
        return ref

    def ref(self, source: Source | None) -> str:
        r = self.add_source(source)
        return f" [{r}]" if r else ""

    @property
    def sources(self) -> list:
        return self._sources


DISCLAIMER = (
    "LongTail Scout is a research tool, not financial advice. Scores are "
    "rule-based heuristics over public market data; always verify contract "
    "addresses and do your own research before trading."
)
ATTRIBUTION = "Market & onchain data powered by CoinGecko API."


# --------------------------------------------------------------------------
# Text renderer
# --------------------------------------------------------------------------

def _render_table_text(table: Table) -> str:
    widths = [len(h) for h in table.headers]
    for row in table.rows:
        for i, cell in enumerate(row):
            widths[i] = max(widths[i], len(str(cell)))
    lines = []
    if table.caption:
        lines.append(table.caption)
    lines.append(" | ".join(h.ljust(widths[i]) for i, h in enumerate(table.headers)))
    lines.append("-+-".join("-" * w for w in widths))
    for row in table.rows:
        lines.append(" | ".join(str(c).ljust(widths[i]) for i, c in enumerate(row)))
    return "\n".join(lines)


def _render_score_text(card: ScoreCard) -> str:
    lines = [f"Safety score: {card.total:.1f}/100 — {card.band} ({card.coverage})"]
    for f in card.factors:
        if f.available:
            lines.append(f"  {f.name}: {f.points:g}/{f.max_points:g} — {f.evidence}")
        else:
            lines.append(f"  {f.name}: not scored — {f.evidence}")
    for flag in card.flags:
        lines.append(f"  ⚠ {flag}: {FLAG_DESCRIPTIONS.get(flag, '')}")
    return "\n".join(lines)


def render_text(report: Report) -> str:
    out = [report.title]
    if report.subtitle:
        out.append(report.subtitle)
    out.append(f"Generated {report.generated_at} UTC · {ATTRIBUTION}")
    for section in report.sections:
        out.append("")
        out.append(f"## {section.heading}")
        for block in section.blocks:
            if isinstance(block, Para):
                out.append(block.text)
            elif isinstance(block, Bullets):
                out.extend(f"- {item}" for item in block.items)
            elif isinstance(block, KV):
                for pair in block.pairs:
                    k, v = pair[0], pair[1]
                    ref = f" [{pair[2]}]" if len(pair) > 2 and pair[2] else ""
                    out.append(f"{k}: {v}{ref}")
            elif isinstance(block, Table):
                out.append(_render_table_text(block))
            elif isinstance(block, ScoreBlock):
                out.append(_render_score_text(block.card))
            elif isinstance(block, Spark):
                out.append(block.caption or "Price sparkline (see HTML report)")
    if report.sources:
        out.append("")
        out.append("## Sources")
        for i, source in enumerate(report.sources, 1):
            out.append(f"[S{i}] {source.label()}")
    out.append("")
    out.append(DISCLAIMER)
    return "\n".join(out)


# --------------------------------------------------------------------------
# HTML renderer
# --------------------------------------------------------------------------

_CSS = """
:root{--bg:#0d1117;--card:#161b22;--line:#30363d;--text:#e6edf3;--muted:#9da7b3;--accent:#58a6ff;--good:#3fb950;--warn:#d29922;--bad:#f85149}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:15px/1.55 -apple-system,'Segoe UI',Roboto,'Helvetica Neue',Arial,sans-serif}
.wrap{max-width:920px;margin:0 auto;padding:32px 20px 64px}
h1{font-size:26px;margin:0 0 4px}.sub{color:var(--muted);margin:0 0 8px}.meta{color:var(--muted);font-size:13px;margin-bottom:24px}
section{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:20px 22px;margin:16px 0}
h2{font-size:18px;margin:0 0 12px;color:var(--accent)}
table{width:100%;border-collapse:collapse;font-size:14px}th,td{text-align:left;padding:6px 8px;border-bottom:1px solid var(--line);vertical-align:top}
th{color:var(--muted);font-weight:600}.caption{color:var(--muted);font-size:13px;margin:0 0 8px}
.kv{display:grid;grid-template-columns:220px 1fr;gap:4px 16px}.kv dt{color:var(--muted)}.kv dd{margin:0}
.score-head{display:flex;align-items:center;gap:16px;margin-bottom:12px}
.score-num{font-size:34px;font-weight:700}.band{font-size:15px;padding:3px 10px;border-radius:999px;border:1px solid var(--line)}
.bar{height:10px;background:#21262d;border-radius:6px;overflow:hidden;margin:8px 0 14px}.bar>i{display:block;height:100%}
.flag{color:var(--warn)}.src{color:var(--muted);font-size:12px}
footer{color:var(--muted);font-size:13px;margin-top:28px}code{background:#21262d;padding:1px 5px;border-radius:5px;font-size:13px}
.pos{color:var(--good)}.neg{color:var(--bad)}
"""


def _score_color(total: float) -> str:
    if total >= 75:
        return "var(--good)"
    if total >= 55:
        return "#a3d977"
    if total >= 35:
        return "var(--warn)"
    return "var(--bad)"


def _spark_svg(candles: list[Candle], width: int = 860, height: int = 120) -> str:
    if len(candles) < 2:
        return ""
    closes = [c.close for c in candles]
    lo, hi = min(closes), max(closes)
    span = (hi - lo) or (hi * 0.01) or 1.0
    step = width / (len(closes) - 1)
    points = []
    for i, value in enumerate(closes):
        x = i * step
        y = height - 8 - (value - lo) / span * (height - 16)
        points.append(f"{x:.1f},{y:.1f}")
    color = "var(--good)" if closes[-1] >= closes[0] else "var(--bad)"
    return (
        f'<svg viewBox="0 0 {width} {height}" width="100%" height="{height}" '
        f'preserveAspectRatio="none" role="img" aria-label="price sparkline">'
        f'<polyline fill="none" stroke="{color}" stroke-width="2" '
        f'points="{" ".join(points)}"/></svg>'
    )


def _render_score_html(card: ScoreCard) -> str:
    color = _score_color(card.total)
    rows = []
    for f in card.factors:
        if f.available:
            pts = f"{f.points:g}/{f.max_points:g}"
        else:
            pts = "—"
        flag = f' <span class="flag">⚠ {html.escape(f.flag)}</span>' if f.flag else ""
        rows.append(
            f"<tr><td>{html.escape(f.name)}</td><td>{pts}</td>"
            f"<td>{html.escape(f.evidence)}{flag}</td></tr>"
        )
    flags_html = ""
    if card.flags:
        items = "".join(
            f'<li><span class="flag">⚠ {html.escape(flag)}</span> — '
            f"{html.escape(FLAG_DESCRIPTIONS.get(flag, ''))}</li>"
            for flag in card.flags
        )
        flags_html = f"<ul>{items}</ul>"
    return (
        f'<div class="score-head"><span class="score-num" style="color:{color}">'
        f"{card.total:.1f}</span><span>/ 100</span>"
        f'<span class="band" style="color:{color}">{html.escape(card.band)}</span>'
        f'<span class="src">{html.escape(card.coverage)}</span></div>'
        f'<div class="bar"><i style="width:{card.total:.1f}%;background:{color}"></i></div>'
        f"<table><tr><th>Factor</th><th>Points</th><th>Evidence</th></tr>{''.join(rows)}</table>"
        f"{flags_html}"
    )


def render_html(report: Report) -> str:
    body = []
    for section in report.sections:
        body.append(f"<section><h2>{html.escape(section.heading)}</h2>")
        for block in section.blocks:
            if isinstance(block, Para):
                body.append(f"<p>{html.escape(block.text)}</p>")
            elif isinstance(block, Bullets):
                items = "".join(f"<li>{html.escape(i)}</li>" for i in block.items)
                body.append(f"<ul>{items}</ul>")
            elif isinstance(block, KV):
                pairs = []
                for pair in block.pairs:
                    ref = (
                        f' <span class="src">[{html.escape(pair[2])}]</span>'
                        if len(pair) > 2 and pair[2]
                        else ""
                    )
                    pairs.append(
                        f"<dt>{html.escape(str(pair[0]))}</dt><dd>{html.escape(str(pair[1]))}{ref}</dd>"
                    )
                body.append(f'<dl class="kv">{"".join(pairs)}</dl>')
            elif isinstance(block, Table):
                caption = (
                    f'<p class="caption">{html.escape(block.caption)}</p>' if block.caption else ""
                )
                head = "".join(f"<th>{html.escape(h)}</th>" for h in block.headers)
                rows = "".join(
                    "<tr>" + "".join(f"<td>{html.escape(str(c))}</td>" for c in row) + "</tr>"
                    for row in block.rows
                )
                body.append(f"{caption}<table><tr>{head}</tr>{rows}</table>")
            elif isinstance(block, ScoreBlock):
                body.append(_render_score_html(block.card))
            elif isinstance(block, Spark):
                caption = (
                    f'<p class="caption">{html.escape(block.caption)}</p>' if block.caption else ""
                )
                body.append(caption + _spark_svg(block.candles))
        body.append("</section>")

    sources_html = ""
    if report.sources:
        items = "".join(
            f"<li>[S{i}] {html.escape(s.label())}</li>"
            for i, s in enumerate(report.sources, 1)
        )
        sources_html = f"<section><h2>Sources</h2><ol>{items}</ol></section>"

    return (
        "<!DOCTYPE html><html lang=\"en\"><head><meta charset=\"utf-8\">"
        f"<title>{html.escape(report.title)} — LongTail Scout</title>"
        f"<style>{_CSS}</style></head><body><div class=\"wrap\">"
        f"<h1>{html.escape(report.title)}</h1>"
        f'<p class="sub">{html.escape(report.subtitle)}</p>'
        f'<p class="meta">Generated {html.escape(report.generated_at)} UTC · {ATTRIBUTION}</p>'
        + "".join(body)
        + sources_html
        + f"<footer><p>{DISCLAIMER}</p><p>LongTail Scout · Built for the CoinGecko "
        "Long Tail hackathon (Superteam Earn).</p></footer>"
        "</div></body></html>"
    )


def render_json(report: Report) -> str:
    def convert(obj):
        if is_dataclass(obj):
            return {k: convert(v) for k, v in asdict(obj).items() if not k.startswith("_")}
        if isinstance(obj, dict):
            return {k: convert(v) for k, v in obj.items()}
        if isinstance(obj, list):
            return [convert(v) for v in obj]
        return obj

    payload = {
        "title": report.title,
        "subtitle": report.subtitle,
        "generated_at": report.generated_at,
        "attribution": ATTRIBUTION,
        "sections": convert(report.sections),
        "sources": [s.label() for s in report.sources],
        "disclaimer": DISCLAIMER,
    }
    return json.dumps(payload, indent=2, ensure_ascii=False)
