"""Self-contained static HTML money-map visualization for one publisher."""
from __future__ import annotations

import collections
import html
import json
from pathlib import Path
from typing import Any

_COLORS = {
    "clean": ("#10b981", "#ecfdf5"),
    "owner_explained": ("#3b82f6", "#eff6ff"),
    "manager_explained": ("#6366f1", "#eef2ff"),
    "known_pattern": ("#0ea5e9", "#f0f9ff"),
    "vendor_declared_direct": ("#f59e0b", "#fffbeb"),
    "id_missing": ("#ef4444", "#fef2f2"),
    "unexplained": ("#dc2626", "#fef2f2"),
    "cant_check": ("#64748b", "#f8fafc"),
}


def _render_flow_svg(report: dict[str, Any]) -> str:
    """Build an inline SVG graph showing Publisher -> Class -> Top Paid Entities + Owners/Managers."""
    site = str(report.get("site", ""))
    counts = report.get("counts", {})
    lines = report.get("lines", [])
    owners = report.get("owners", [])
    managers = [m["domain"] for m in report.get("managers", [])]

    active_classes = [(cls, n) for cls, n in counts.items() if n > 0]
    paid_by_cls: dict[tuple[str, str], int] = collections.Counter()
    paid_totals: dict[str, int] = collections.Counter()
    for l in lines:
        paid = l.get("paid_domain") or ("(unlisted)" if l.get("class") in ("id_missing", "known_pattern") and not l.get("paid_domain") else "(unavailable/confidential)")
        paid_totals[paid] += 1
        paid_by_cls[(l.get("class", "cant_check"), paid)] += 1

    top_paid = [p for p, _ in paid_totals.most_common(9)]
    n_mid = max(1, len(active_classes))
    n_right = max(1, len(top_paid))
    height = max(290, 48 + max(n_mid, n_right) * 34)
    width = 1040

    elems: list[str] = []
    # Left column: Publisher + declared OWNERDOMAIN / MANAGERDOMAIN nodes
    pub_y = height // 2 - 20
    elems.append(
        f'<rect x="20" y="{pub_y - 22}" width="210" height="44" rx="10" fill="#0f172a" stroke="#38bdf8" stroke-width="2"/>'
        f'<text x="125" y="{pub_y + 5}" text-anchor="middle" fill="#f8fafc" font-size="13" font-weight="700">{html.escape(site[:26])}</text>'
    )
    rel_y = pub_y + 42
    for o in owners[:2]:
        elems.append(
            f'<line x1="125" y1="{pub_y + 22}" x2="125" y2="{rel_y}" stroke="#3b82f6" stroke-width="1.5" stroke-dasharray="4 3"/>'
            f'<rect x="30" y="{rel_y}" width="190" height="28" rx="7" fill="#eff6ff" stroke="#3b82f6"/>'
            f'<text x="125" y="{rel_y + 18}" text-anchor="middle" fill="#1d4ed8" font-size="11" font-weight="600">OWNER: {html.escape(o[:20])}</text>'
        )
        rel_y += 38
    for m in managers[:2]:
        if rel_y + 28 < height:
            elems.append(
                f'<line x1="125" y1="{pub_y + 22}" x2="125" y2="{rel_y}" stroke="#6366f1" stroke-width="1.5" stroke-dasharray="4 3"/>'
                f'<rect x="30" y="{rel_y}" width="190" height="28" rx="7" fill="#eef2ff" stroke="#6366f1"/>'
                f'<text x="125" y="{rel_y + 18}" text-anchor="middle" fill="#4338ca" font-size="11" font-weight="600">MGR: {html.escape(m[:22])}</text>'
            )
            rel_y += 38

    # Middle column: Classification nodes
    mid_coords: dict[str, tuple[int, int]] = {}
    mid_step = (height - 40) / max(1, n_mid)
    max_cls_n = max((n for _, n in active_classes), default=1)
    for i, (cls, n) in enumerate(active_classes):
        cy = int(28 + mid_step * (i + 0.5))
        mid_coords[cls] = (400, cy)
        fg, bg = _COLORS.get(cls, ("#475569", "#f1f5f9"))
        sw = max(1.5, min(9.0, 1.5 + 7.5 * (n / max_cls_n)))
        elems.append(
            f'<path d="M 230 {pub_y} C 315 {pub_y}, 315 {cy}, 400 {cy}" fill="none" stroke="{fg}" stroke-opacity="0.55" stroke-width="{sw:.1f}"/>'
        )
        elems.append(
            f'<rect x="400" y="{cy - 14}" width="230" height="28" rx="8" fill="{bg}" stroke="{fg}" stroke-width="1.5" '
            f'style="cursor:pointer" onclick="filterClass(\'{html.escape(cls)}\')"/>'
            f'<text x="515" y="{cy + 4}" text-anchor="middle" fill="{fg}" font-size="11.5" font-weight="700">'
            f'{html.escape(cls)}: {n:,}</text>'
        )

    # Right column: Top Paid Entities / Buckets
    right_coords: dict[str, int] = {}
    right_step = (height - 40) / max(1, n_right)
    for i, paid in enumerate(top_paid):
        ry = int(28 + right_step * (i + 0.5))
        right_coords[paid] = ry
        tot = paid_totals[paid]
        elems.append(
            f'<rect x="780" y="{ry - 13}" width="240" height="26" rx="7" fill="#ffffff" stroke="#cbd5e1" stroke-width="1.5"/>'
            f'<text x="900" y="{ry + 4}" text-anchor="middle" fill="#0f172a" font-size="11.5" font-weight="600">'
            f'{html.escape(paid[:26])} ({tot:,})</text>'
        )

    max_edge = max((v for (_, p), v in paid_by_cls.items() if p in right_coords), default=1)
    for (cls, paid), n in paid_by_cls.items():
        if cls in mid_coords and paid in right_coords:
            _, cy = mid_coords[cls]
            ry = right_coords[paid]
            fg, _ = _COLORS.get(cls, ("#475569", "#f1f5f9"))
            sw = max(1.0, min(6.5, 1.0 + 5.5 * (n / max_edge)))
            elems.append(
                f'<path d="M 630 {cy} C 705 {cy}, 705 {ry}, 780 {ry}" fill="none" stroke="{fg}" stroke-opacity="0.4" stroke-width="{sw:.1f}"/>'
            )

    return (
        f'<svg viewBox="0 0 {width} {height}" style="width:100%;height:auto;background:#ffffff;border-radius:10px;'
        f'box-shadow:0 1px 3px rgba(0,0,0,.06);margin-bottom:1.25rem">'
        + "".join(elems)
        + "</svg>"
    )


def render_domain_html(report: dict[str, Any], chains: dict[str, Any] | None = None) -> str:
    """Render an offline interactive HTML money map for `explain_domain()` output."""
    site = html.escape(str(report.get("site", "")))
    counts = report.get("counts", {})
    total = max(1, report.get("direct_total", 0))
    owners = ", ".join(report.get("owners", [])) or "None declared"
    managers = ", ".join(
        f"{m['domain']} ({m['country']})" if m.get("country") else m["domain"]
        for m in report.get("managers", [])
    ) or "None declared"

    cards_html = []
    bar_segs = []
    for cls, n in counts.items():
        fg, bg = _COLORS.get(cls, ("#475569", "#f1f5f9"))
        pct = 100.0 * n / total
        cards_html.append(
            f'<button class="card" data-cls="{html.escape(cls)}" style="border-color:{fg};background:{bg}" '
            f'onclick="filterClass(\'{html.escape(cls)}\')">'
            f'<div class="card-num" style="color:{fg}">{n:,}</div>'
            f'<div class="card-lbl">{html.escape(cls)} ({pct:.1f}%)</div></button>'
        )
        if n > 0:
            bar_segs.append(
                f'<div title="{html.escape(cls)}: {n} ({pct:.1f}%)" '
                f'style="width:{pct:.3f}%;background:{fg};height:100%"></div>'
            )

    rows_html = []
    for line in report.get("lines", []):
        cls = line.get("class", "cant_check")
        fg, bg = _COLORS.get(cls, ("#475569", "#f1f5f9"))
        ev_html = "<br>".join(html.escape(str(e)) for e in line.get("evidence", []))
        paid = html.escape(str(line.get("paid_domain") or "—"))
        pat = f" ({html.escape(str(line['pattern']))})" if line.get("pattern") else ""
        rows_html.append(
            f'<tr data-cls="{html.escape(str(cls))}">'
            f'<td><span class="badge" style="color:{fg};background:{bg};border:1px solid {fg}">'
            f'{html.escape(str(cls))}{pat}</span></td>'
            f'<td><code>{html.escape(str(line["system"]))}</code></td>'
            f'<td><code>{html.escape(str(line["seller_id"]))}</code></td>'
            f'<td><code>{paid}</code></td>'
            f'<td>{html.escape(str(line.get("seller_type") or "—"))}</td>'
            f'<td class="ev">{ev_html}</td>'
            f"</tr>"
        )

    chain_items = []
    for c in (chains or {}).get("trails", [])[:12]:
        steps = " → ".join(
            f"{html.escape(str(st.get('business', '')))} pays via <code>{html.escape(str(st.get('account', '')))}</code>"
            for st in c.get("steps", [])
        )
        last = html.escape(str((c.get("steps") or [{}])[-1].get("pays", "")))
        chain_items.append(f"<li>{steps} → <strong>{last}</strong></li>")
    chains_section = (
        f'<section><h2>Money trails back to the site</h2><p class="note">Routes the public records allow (snapshot date), not observed transactions.</p><ul>{"".join(chain_items)}</ul></section>'
        if chain_items
        else ""
    )

    rev_items = []
    for rc in report.get("reverse_claims_sample", [])[:12]:
        rev_items.append(f"<li>{html.escape(rc.get('note', ''))}</li>")
    rev_section = (
        f'<section><h2>Reverse Claims ({report.get("reverse_claims_total", 0)} total)</h2><ul>{"".join(rev_items)}</ul></section>'
        if rev_items
        else ""
    )

    flow_svg = _render_flow_svg(report)
    payload_json = json.dumps({"site": report.get("site"), "counts": counts})
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Daylight Money Map — {site}</title>
<style>
  body {{ font-family: system-ui, -apple-system, sans-serif; margin: 2rem auto; max-width: 1180px; color: #0f172a; background: #f8fafc; line-height: 1.45; }}
  header {{ background: #0f172a; color: #f8fafc; padding: 1.5rem 2rem; border-radius: 12px; margin-bottom: 1.5rem; }}
  header h1 {{ margin: 0 0 .35rem; font-size: 1.6rem; }}
  .meta {{ color: #cbd5e1; font-size: .92rem; }}
  .bar {{ display: flex; height: 14px; border-radius: 999px; overflow: hidden; background: #e2e8f0; margin: 1rem 0 1.25rem; }}
  .cards {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: .75rem; margin-bottom: 1.5rem; }}
  .card {{ text-align: left; padding: .85rem 1rem; border-radius: 10px; border: 1.5px solid; cursor: pointer; }}
  .card-num {{ font-size: 1.4rem; font-weight: 700; }}
  .card-lbl {{ font-size: .82rem; color: #334155; }}
  .controls {{ display: flex; gap: .75rem; align-items: center; margin-bottom: .75rem; }}
  .controls button {{ padding: .4rem .8rem; border-radius: 6px; border: 1px solid #cbd5e1; background: #fff; cursor: pointer; }}
  table {{ width: 100%; border-collapse: collapse; background: #fff; border-radius: 10px; overflow: hidden; box-shadow: 0 1px 3px rgba(0,0,0,.06); }}
  th, td {{ padding: .6rem .75rem; border-bottom: 1px solid #e2e8f0; text-align: left; font-size: .88rem; vertical-align: top; }}
  th {{ background: #f1f5f9; font-weight: 600; }}
  .badge {{ display: inline-block; padding: .15rem .5rem; border-radius: 999px; font-size: .78rem; font-weight: 600; white-space: nowrap; }}
  .ev {{ font-size: .8rem; color: #334155; }}
  section {{ background: #fff; padding: 1.25rem 1.5rem; border-radius: 10px; margin-top: 1.25rem; box-shadow: 0 1px 3px rgba(0,0,0,.06); }}
  code {{ font-family: ui-monospace, SFMono-Regular, monospace; font-size: .84em; }}
</style>
</head>
<body>
<header>
  <h1>Daylight Money Map: {site}</h1>
  <div class="meta">Tranco rank #{report.get("rank", "—")} · DIRECT lines: {report.get("direct_total", 0):,} · RESELLER lines: {report.get("reseller_total", 0):,}</div>
  <div class="meta">OWNERDOMAIN: {html.escape(owners)} · MANAGERDOMAIN: {html.escape(managers)}</div>
</header>
<div class="bar">{"".join(bar_segs)}</div>
{flow_svg}
<div class="cards">{"".join(cards_html)}</div>
<div class="controls">
  <button onclick="filterClass('ALL')">Show all ({len(report.get("lines", []))})</button>
  <span id="filter-label" style="color:#475569;font-size:.9rem">Showing all classes</span>
</div>
<table>
  <thead><tr><th>Class</th><th>Ad System</th><th>Seller ID</th><th>Paid Entity</th><th>Seller Type</th><th>Evidence Path</th></tr></thead>
  <tbody>{"".join(rows_html)}</tbody>
</table>
{chains_section}
{rev_section}
<script>
const SUMMARY = {payload_json};
function filterClass(cls) {{
  document.querySelectorAll('tbody tr').forEach(tr => {{
    tr.style.display = (cls === 'ALL' || tr.dataset.cls === cls) ? '' : 'none';
  }});
  document.getElementById('filter-label').textContent = cls === 'ALL' ? 'Showing all classes' : 'Filtered to: ' + cls;
}}
</script>
</body>
</html>"""


def write_domain_html(out_path: str | Path, report: dict[str, Any], chains: dict[str, Any] | None = None) -> Path:
    p = Path(out_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(render_domain_html(report, chains=chains), encoding="utf-8")
    return p
