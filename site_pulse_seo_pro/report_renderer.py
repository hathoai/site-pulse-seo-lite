"""
SitePulse SEO Pro — Client-Ready Dark-Mode HTML5 Technical SEO Scorecard Renderer.
"""

from __future__ import annotations

import html
from datetime import datetime, timezone
from typing import Any, Dict


def _esc(val: Any) -> str:
    return html.escape(str(val if val is not None else ""))


def render_seo_scorecard_html(audit: Dict[str, Any]) -> str:
    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    score = float(audit.get("overall_seo_score", 0.0))
    grade = _esc(audit.get("grade", "C"))
    color = "#10b981" if score >= 85 else "#f59e0b" if score >= 65 else "#ef4444"
    sevs = audit.get("severity_counts") or {}

    page_rows = []
    for p in audit.get("pages", []):
        p_color = "#10b981" if p["score"] >= 85 else "#f59e0b" if p["score"] >= 65 else "#ef4444"
        schemas = ", ".join(p.get("valid_schemas") or []) or "None"
        page_rows.append(
            f"<tr>"
            f"<td><code>{_esc(p['page'])}</code></td>"
            f"<td style='color:{p_color};font-weight:700;'>{p['score']}/100</td>"
            f"<td>{_esc(p['title'][:52] or '(Missing)')} <small style='color:#94a3b8;'>({p['title_len']})</small></td>"
            f"<td>{p['word_count']}</td>"
            f"<td>{p['images_missing_alt']}/{p['image_count']}</td>"
            f"<td>{_esc(schemas)}</td>"
            f"<td>{len(p.get('issues') or [])}</td>"
            f"</tr>"
        )

    sev_order = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3, "INFO": 4}
    sorted_issues = sorted(audit.get("issues", []), key=lambda x: sev_order.get(x["severity"], 9))
    issue_rows = []
    for iss in sorted_issues:
        s = iss["severity"]
        cls = "b-crit" if s == "CRITICAL" else "b-high" if s == "HIGH" else "b-med" if s == "MEDIUM" else "b-low"
        issue_rows.append(
            f"<tr>"
            f"<td><span class='badge {cls}'>{_esc(s)}</span></td>"
            f"<td><code>{_esc(iss['code'])}</code></td>"
            f"<td><code>{_esc(iss['page'])}</code></td>"
            f"<td>{_esc(iss['detail'])}</td>"
            f"<td style='color:#93c5fd;'>{_esc(iss['fix'])}</td>"
            f"</tr>"
        )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>SitePulse SEO Pro — Technical SEO Audit Scorecard</title>
<style>
  :root {{ --bg:#070c18; --card:#0f172a; --border:#1e293b; --text:#e2e8f0; --muted:#94a3b8; }}
  * {{ box-sizing:border-box; }}
  body {{ margin:0; font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Inter,sans-serif; background:var(--bg); color:var(--text); padding:28px; }}
  .wrap {{ max-width:1180px; margin:0 auto; }}
  .hero {{ display:flex; justify-content:space-between; align-items:center; gap:20px; background:linear-gradient(135deg,#0f172a,#1a103d); border:1px solid var(--border); border-radius:16px; padding:24px 28px; margin-bottom:20px; }}
  .hero h1 {{ margin:0 0 6px; font-size:25px; }}
  .hero p {{ margin:0; color:var(--muted); font-size:13px; }}
  .score {{ text-align:center; border:2px solid {color}; border-radius:14px; padding:12px 22px; background:#091122; min-width:130px; }}
  .score .n {{ font-size:32px; font-weight:800; color:{color}; line-height:1; }}
  .grid-4 {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(190px,1fr)); gap:14px; margin-bottom:20px; }}
  .kpi {{ background:var(--card); border:1px solid var(--border); border-radius:12px; padding:16px; }}
  .kpi .k {{ font-size:11px; color:var(--muted); text-transform:uppercase; }}
  .kpi .v {{ font-size:24px; font-weight:800; margin-top:6px; }}
  .panel {{ background:var(--card); border:1px solid var(--border); border-radius:14px; padding:20px; margin-bottom:20px; }}
  .panel h2 {{ margin:0 0 14px; font-size:18px; }}
  table {{ width:100%; border-collapse:collapse; font-size:13px; }}
  th, td {{ text-align:left; padding:10px 12px; border-bottom:1px solid var(--border); vertical-align:top; }}
  th {{ color:var(--muted); font-size:11px; text-transform:uppercase; }}
  .badge {{ padding:3px 8px; border-radius:999px; font-size:11px; font-weight:700; display:inline-block; }}
  .b-crit {{ background:#ef444425; color:#f87171; border:1px solid #ef444455; }}
  .b-high {{ background:#f9731625; color:#fb923c; border:1px solid #f9731655; }}
  .b-med {{ background:#eab30825; color:#facc15; border:1px solid #eab30855; }}
  .b-low {{ background:#38bdf825; color:#7dd3fc; border:1px solid #38bdf855; }}
  code {{ font-family:ui-monospace,SFMono-Regular,Menlo,monospace; font-size:12px; }}
  .footer {{ text-align:center; color:var(--muted); font-size:12px; margin-top:20px; }}
  @media print {{ body {{ background:#fff; color:#111; }} .panel,.kpi,.hero {{ background:#fff; border-color:#cbd5e1; }} }}
</style>
</head>
<body>
<div class="wrap">
  <div class="hero">
    <div>
      <h1>SitePulse SEO Pro — Client Technical SEO Scorecard</h1>
      <p>Target: <strong>{_esc(audit['site'])}</strong> &bull; Pages Audited: {audit['pages_audited']} &bull; Sitemap URLs: {audit['sitemap_url_count']} &bull; Generated: {now_str}</p>
    </div>
    <div class="score">
      <div class="n">{score:.1f}</div>
      <div style="font-size:12px;color:#94a3b8;margin-top:4px;">SEO Grade {grade}</div>
    </div>
  </div>

  <div class="grid-4">
    <div class="kpi"><div class="k">Critical / High Issues</div><div class="v" style="color:#f87171;">{sevs.get('CRITICAL', 0)} / {sevs.get('HIGH', 0)}</div></div>
    <div class="kpi"><div class="k">Broken Internal Links</div><div class="v">{len(audit.get('broken_internal_links') or [])}</div></div>
    <div class="kpi"><div class="k">Orphan Pages</div><div class="v">{len(audit.get('orphan_pages') or [])}</div></div>
    <div class="kpi"><div class="k">Sitemap Ghost URLs</div><div class="v">{len(audit.get('sitemap_ghost_urls') or [])}</div></div>
  </div>

  <section class="panel">
    <h2>Page-by-Page Technical Breakdown</h2>
    <div style="overflow-x:auto;">
      <table>
        <thead><tr><th>Page Route</th><th>Score</th><th>Title (len)</th><th>Words</th><th>Missing Alt</th><th>Schema.org</th><th>Issues</th></tr></thead>
        <tbody>{"".join(page_rows)}</tbody>
      </table>
    </div>
  </section>

  <section class="panel">
    <h2>Prioritized Remediation Action Plan ({audit['total_issues']} Findings)</h2>
    <div style="overflow-x:auto;">
      <table>
        <thead><tr><th>Severity</th><th>Rule Code</th><th>Page</th><th>Finding</th><th>Recommended Fix</th></tr></thead>
        <tbody>{"".join(issue_rows)}</tbody>
      </table>
    </div>
  </section>

  <div class="footer">Generated 100% locally by SitePulse SEO Pro v1.0 &bull; Print to PDF via Ctrl/Cmd+P</div>
</div>
</body>
</html>"""
