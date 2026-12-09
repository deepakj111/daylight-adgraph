"""How many intermediary-paid DIRECT lines have a money trail back to the site?

For every site, a DIRECT line in class `vendor_declared_direct` or `known_pattern` is paid to an intermediary.
The line is "trail-closed" when that intermediary pays the site (or its declared owner/manager) back through
its own exchange within 1-2 hops (`queries.closed_trail_businesses`). Trails are routes the public records
allow on the snapshot date, not observed transactions.

  python scripts/trail_coverage.py --db data/daylight.rl --out results/money_trails.json
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter
from pathlib import Path

from daylight.queries import closed_trail_businesses, open_db

CLASSES = ["vendor_declared_direct", "known_pattern"]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="data/daylight.rl")
    ap.add_argument("--out", default="results/money_trails.json")
    a = ap.parse_args()

    db = open_db(a.db, timeout_secs=60.0)
    sites = [r["site"] for r in db.execute(
        """
        MATCH (p:Publisher)-[d:DECLARES {relationship: 'DIRECT'}]->(:Account)
        WHERE d.class IN $classes
        RETURN DISTINCT p.name AS site ORDER BY site
        """,
        {"classes": CLASSES},
    ).fetchall()]
    print(f"{len(sites)} sites with intermediary-paid DIRECT lines", flush=True)

    totals: Counter = Counter()
    per_site = {}
    errors = {}
    t0 = time.time()
    for i, site in enumerate(sites, 1):
        try:
            closed = closed_trail_businesses(db, site, max_depth=2)
            rows = db.execute(
                """
                MATCH (p:Publisher {name: $site})-[d:DECLARES {relationship: 'DIRECT'}]->(:Account)-[:PAID_TO]->(d0:Domain)
                WHERE d.class IN $classes
                RETURN d.class AS class, d0.name AS paid, count(*) AS n
                """,
                {"site": site, "classes": CLASSES},
            ).fetchall()
        except Exception as e:  # record and continue; one bad site must not stop the run
            errors[site] = f"{type(e).__name__}: {e}"[:200]
            continue
        site_counts: Counter = Counter()
        for r in rows:
            hops = closed.get(r["paid"])
            site_counts[f"{r['class']}:lines"] += r["n"]
            if hops == 1:
                site_counts[f"{r['class']}:closed_1hop"] += r["n"]
            elif hops == 2:
                site_counts[f"{r['class']}:closed_2hop"] += r["n"]
        totals.update(site_counts)
        totals["sites_with_any_closed"] += 1 if closed else 0
        per_site[site] = dict(site_counts)
        if i % 100 == 0:
            print(f"{i}/{len(sites)} sites, {time.time() - t0:.0f}s", flush=True)

    summary = {}
    for c in CLASSES:
        lines = totals[f"{c}:lines"]
        c1, c2 = totals[f"{c}:closed_1hop"], totals[f"{c}:closed_2hop"]
        summary[c] = {
            "lines": lines,
            "closed_1hop": c1,
            "closed_2hop": c2,
            "closed_pct": round(100.0 * (c1 + c2) / lines, 2) if lines else 0.0,
        }
    out = {
        "description": __doc__.strip().splitlines()[0],
        "sites": len(sites),
        "sites_with_any_closed_trail": totals["sites_with_any_closed"],
        "errors": errors,
        "seconds": round(time.time() - t0),
        "summary": summary,
        "per_site": per_site,
    }
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(out, indent=1, sort_keys=True), encoding="utf-8")
    print(json.dumps({k: v for k, v in out.items() if k != "per_site"}, indent=1))
    sys.exit(0)


if __name__ == "__main__":
    main()
