from __future__ import annotations

import html
import json
import math
from pathlib import Path

from babb.schema import BenchmarkRun

AXIS_LABELS = {
    "systems_perf": "Systems Perf",
    "fullstack_perf": "Backend Perf",
    "fullstack_shipping": "Full-Stack",
    "systems_craft": "Systems Craft",
    "engineering_judgment": "PR Judgment",
}

PALETTE = ["#38bdf8", "#34d399", "#f472b6", "#fbbf24", "#a78bfa", "#fb7185"]


def _radar_svg(runs: list[BenchmarkRun]) -> str:
    axes = list(AXIS_LABELS.keys())
    cx, cy, r = 175.0, 165.0, 115.0
    n = len(axes)
    parts = ['<svg viewBox="0 0 350 330" width="350" height="330" class="radar">']
    for ring in (25, 50, 75, 100):
        rr = r * ring / 100.0
        pts = []
        for i in range(n):
            ang = -math.pi / 2 + 2 * math.pi * i / n
            pts.append(f"{cx + rr * math.cos(ang):.1f},{cy + rr * math.sin(ang):.1f}")
        parts.append(f'<polygon points="{" ".join(pts)}" fill="none" stroke="#334155" stroke-width="1"/>')
    for i, ax in enumerate(axes):
        ang = -math.pi / 2 + 2 * math.pi * i / n
        x2, y2 = cx + r * math.cos(ang), cy + r * math.sin(ang)
        lx, ly = cx + (r + 22) * math.cos(ang), cy + (r + 18) * math.sin(ang)
        parts.append(f'<line x1="{cx}" y1="{cy}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="#334155" stroke-width="1"/>')
        parts.append(
            f'<text x="{lx:.1f}" y="{ly:.1f}" text-anchor="middle" fill="#cbd5e1" font-size="11">{html.escape(AXIS_LABELS[ax])}</text>'
        )
    for idx, run in enumerate(runs[:6]):
        color = PALETTE[idx % len(PALETTE)]
        pts = []
        for i, ax in enumerate(axes):
            val = float(run.axis_scores.get(ax, 0.0))
            rr = r * max(0.0, min(100.0, val)) / 100.0
            ang = -math.pi / 2 + 2 * math.pi * i / n
            pts.append(f"{cx + rr * math.cos(ang):.1f},{cy + rr * math.sin(ang):.1f}")
        parts.append(
            f'<polygon points="{" ".join(pts)}" fill="{color}" fill-opacity="0.18" stroke="{color}" stroke-width="2.2"/>'
        )
    parts.append("</svg>")
    return "\n".join(parts)


def render_html_report(runs: list[BenchmarkRun], output_path: Path) -> Path:
    ranked = sorted(runs, key=lambda r: r.overall_score, reverse=True)
    primary = ranked[0]

    leaderboard_rows = []
    for idx, r in enumerate(ranked, 1):
        color = PALETTE[(idx - 1) % len(PALETTE)]
        leaderboard_rows.append(
            f"<tr>"
            f"<td><span class='dot' style='background:{color}'></span>#{idx}</td>"
            f"<td><strong>{html.escape(r.label)}</strong><div class='sub'>{html.escape(r.provider)}/{html.escape(r.model)}</div></td>"
            f"<td class='num strong'>{r.overall_score:.1f}</td>"
            f"<td class='num'>{r.perf_track_score:.1f}</td>"
            f"<td class='num'>{r.real_world_track_score:.1f}</td>"
            f"<td class='num'>{r.pass_rate:.1f}%</td>"
            f"<td class='num'>{r.total_tokens:,}</td>"
            f"<td class='num'>{r.total_seconds:.1f}s</td>"
            f"</tr>"
        )

    task_rows = []
    for res in primary.results:
        if res.skipped:
            status = f"<span class='badge skip'>SKIP ({html.escape(res.skip_reason or 'gpu')})</span>"
            perf_cell = "—"
            score_cell = "—"
        else:
            status = "<span class='badge pass'>PASS</span>" if res.correctness_passed else "<span class='badge fail'>FAIL</span>"
            if res.perf:
                noise = " <span class='badge warn'>NOISY</span>" if res.perf.noisy else ""
                rss_str = f" · RSS {res.perf.rss_ratio:.1f}x" if res.perf.rss_ratio > 1.05 else ""
                perf_cell = (
                    f"<strong>{res.perf.effective_speedup:.2f}x</strong> "
                    f"<span class='sub'>({res.perf.baseline_median_ms:.1f}ms → {res.perf.candidate_median_ms:.1f}ms, "
                    f"CV {res.perf.candidate_cv*100:.1f}%{rss_str})</span>{noise}"
                )
            else:
                perf_cell = "<span class='sub'>behavioral</span>"
            score_cell = f"<strong>{res.final_score:.1f}</strong>"
        hyg = "<span class='badge pass'>clean</span>" if res.hygiene.passed else f"<span class='badge warn'>-{res.hygiene.penalty:.0f}pt</span>"
        task_rows.append(
            f"<tr>"
            f"<td><code>{html.escape(res.task_id)}</code><div class='sub'>{html.escape(res.title)}</div></td>"
            f"<td>{html.escape(AXIS_LABELS.get(res.axis, res.axis))}</td>"
            f"<td>{html.escape(res.language)}</td>"
            f"<td class='num'>{res.weight:.0f}%</td>"
            f"<td>{status}</td>"
            f"<td>{perf_cell}</td>"
            f"<td>{hyg}</td>"
            f"<td class='num'>{score_cell}</td>"
            f"</tr>"
        )

    doc = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>BABB — Real-World AI Coding &amp; Perf Benchmark</title>
<style>
  :root {{ --bg:#0b1120; --card:#111827; --border:#1f2937; --text:#e5e7eb; --muted:#94a3b8; --accent:#38bdf8; }}
  * {{ box-sizing:border-box; }}
  body {{ margin:0; font-family:ui-sans-serif,system-ui,-apple-system,sans-serif; background:var(--bg); color:var(--text); line-height:1.5; }}
  .wrap {{ max-width:1160px; margin:0 auto; padding:32px 20px 64px; }}
  h1 {{ margin:0 0 6px; font-size:28px; letter-spacing:-0.02em; }}
  .lead {{ color:var(--muted); margin:0 0 24px; font-size:15px; }}
  .grid {{ display:grid; grid-template-columns:1.35fr 1fr; gap:20px; margin-bottom:24px; }}
  @media (max-width:860px) {{ .grid {{ grid-template-columns:1fr; }} }}
  .card {{ background:var(--card); border:1px solid var(--border); border-radius:12px; padding:20px; }}
  h2 {{ margin:0 0 14px; font-size:16px; color:#f8fafc; }}
  table {{ width:100%; border-collapse:collapse; font-size:13.5px; }}
  th, td {{ padding:10px 8px; border-bottom:1px solid var(--border); text-align:left; vertical-align:top; }}
  th {{ color:var(--muted); font-weight:600; font-size:12px; text-transform:uppercase; letter-spacing:0.04em; }}
  .num {{ text-align:right; font-variant-numeric:tabular-nums; }}
  .strong {{ font-size:16px; color:#38bdf8; font-weight:700; }}
  .sub {{ color:var(--muted); font-size:12px; }}
  .dot {{ display:inline-block; width:9px; height:9px; border-radius:50%; margin-right:6px; }}
  .badge {{ display:inline-block; padding:2px 7px; border-radius:999px; font-size:11px; font-weight:600; }}
  .pass {{ background:#064e3b; color:#6ee7b7; }}
  .fail {{ background:#7f1d1d; color:#fca5a5; }}
  .warn {{ background:#78350f; color:#fcd34d; }}
  .skip {{ background:#1e293b; color:#94a3b8; }}
  .radar-wrap {{ display:flex; align-items:center; justify-content:center; }}
  code {{ font-family:ui-monospace,SFMono-Regular,Menlo,monospace; font-size:12.5px; color:#7dd3fc; }}
</style>
</head>
<body>
<div class="wrap">
  <h1>BABB — AI Coding &amp; Performance Benchmark</h1>
  <p class="lead">Weighted 55% high-level performance engineering (systems, backend tail-latency, GPU kernels) + 45% real-world coding workflows (full-stack shipping, migrations, legacy refactors, race bugs, wire protocols, PR bug audits). Interleaved A/B timing with capped log-speedup scoring.</p>
  <div class="grid">
    <div class="card">
      <h2>Leaderboard</h2>
      <table>
        <thead><tr><th>Rank</th><th>Model / Run</th><th class="num">Overall</th><th class="num">Perf</th><th class="num">Real</th><th class="num">Pass%</th><th class="num">Tokens</th><th class="num">Time</th></tr></thead>
        <tbody>{"".join(leaderboard_rows)}</tbody>
      </table>
    </div>
    <div class="card">
      <h2>5-Axis Capability Profile</h2>
      <div class="radar-wrap">{_radar_svg(ranked)}</div>
    </div>
  </div>
  <div class="card">
    <h2>Task Breakdown — {html.escape(primary.label)} ({html.escape(primary.model)})</h2>
    <table>
      <thead><tr><th>Task</th><th>Axis</th><th>Lang</th><th class="num">Wt</th><th>Status</th><th>Perf / Signal</th><th>Hygiene</th><th class="num">Score</th></tr></thead>
      <tbody>{"".join(task_rows)}</tbody>
    </table>
  </div>
</div>
<script>window.__BABB_RUNS__ = {json.dumps([r.to_dict() for r in ranked])};</script>
</body>
</html>
"""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(doc, encoding="utf-8")
    return output_path
