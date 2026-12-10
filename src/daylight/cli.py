"""daylight command line."""
from __future__ import annotations

import argparse
import json
import os

# Store used by the query commands: the full store, or set DAYLIGHT_DB=data/daylight-demo.rl for the small demo store.
DB_DEFAULT = os.environ.get("DAYLIGHT_DB", "data/daylight.rl")
DB_HELP = "Relate store to read (default: $DAYLIGHT_DB or data/daylight.rl; data/daylight-demo.rl is the small demo store)"


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="daylight", description="Follow the ad money through the programmatic supply chain.")
    sub = p.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("crawl", help="Crawl ads.txt, app-ads.txt and sellers.json into a dated snapshot")
    c.add_argument("--out", default="data/snapshot")
    c.add_argument("--cache", default="data/cache")
    c.add_argument("--tranco-id", default="648YX", help="Tranco list ID (cite it; keeps the crawl reproducible)")
    c.add_argument("--top", type=int, default=12000, help="How many top Tranco domains to check")
    c.add_argument("--max-systems", type=int, default=80, help="How many ad systems' sellers.json to fetch")
    c.add_argument("--workers", type=int, default=96, help="Concurrent publisher hosts (each host is hit at most a few times)")

    b = sub.add_parser("build", help="Build and classify the Relate graph (single .rl file) from a committed snapshot, offline")
    b.add_argument("--snapshot", default=None, help="Snapshot directory (default: latest under data/snapshot)")
    b.add_argument("--db", default="data/daylight.rl", help="Output store path")
    b.add_argument("--work", default="data/build")
    b.add_argument("--relate", default="relate", help="Path to the relate CLI")
    b.add_argument("--rules", default=None, help="Path to known_patterns.yaml")

    ex = sub.add_parser("explain", help="Explain a publisher's DIRECT ads.txt declarations with evidence paths")
    ex.add_argument("site", help="Publisher domain (e.g. cnn.com)")
    ex.add_argument("--db", default=DB_DEFAULT, help=DB_HELP)
    ex.add_argument("--anonymise", action="store_true", help="Show companies other than the site/owner/manager/Google as Company A, B, ... (for recordings)")
    ex.add_argument("--limit", type=int, default=25)
    ex.add_argument("--include-clean", action="store_true")

    vp = sub.add_parser("verify", help="Verify an OpenRTB schain JSON array for a publisher")
    vp.add_argument("site")
    vp.add_argument("schain", help="JSON array of {asi, sid, hp} hops")
    vp.add_argument("--db", default=DB_DEFAULT, help=DB_HELP)
    vp.add_argument("--anonymise", action="store_true", help="Show companies other than the site/owner/manager/Google as Company A, B, ... (for recordings)")

    tc = sub.add_parser("top-causes", help="Roll up non-clean DIRECT lines to controlling paid entities")
    tc.add_argument("--db", default=DB_DEFAULT, help=DB_HELP)
    tc.add_argument("--anonymise", action="store_true", help="Show companies other than the site/owner/manager/Google as Company A, B, ... (for recordings)")
    tc.add_argument("--limit", type=int, default=15)
    tc.add_argument("--include-known-patterns", action="store_true")

    ch = sub.add_parser("chains", help="Money trails from the businesses paid for a site's lines back to the site (1-2 hops)")
    ch.add_argument("site")
    ch.add_argument("--db", default=DB_DEFAULT, help=DB_HELP)
    ch.add_argument("--anonymise", action="store_true", help="Show companies other than the site/owner/manager/Google as Company A, B, ... (for recordings)")
    ch.add_argument("--max-depth", type=int, default=2, choices=[1, 2])
    ch.add_argument("--limit", type=int, default=20)

    rc = sub.add_parser("reverse-claims", help="Find sellers.json PUBLISHER entries paid to `site` not in its ads.txt")
    rc.add_argument("site")
    rc.add_argument("--db", default=DB_DEFAULT, help=DB_HELP)
    rc.add_argument("--anonymise", action="store_true", help="Show companies other than the site/owner/manager/Google as Company A, B, ... (for recordings)")
    rc.add_argument("--limit", type=int, default=25)

    st = sub.add_parser("stats", help="Print overall graph and classification statistics")
    st.add_argument("--db", default=DB_DEFAULT, help=DB_HELP)

    vz = sub.add_parser("viz", help="Generate a static HTML money-map visualization for one publisher")
    vz.add_argument("site")
    vz.add_argument("--db", default=DB_DEFAULT, help=DB_HELP)
    vz.add_argument("--anonymise", action="store_true", help="Show companies other than the site/owner/manager/Google as Company A, B, ... (for recordings)")
    vz.add_argument("--out", default=None, help="Output HTML path (default: data/viz/<site>.html)")
    vz.add_argument("--limit", type=int, default=2000)

    ms = sub.add_parser("serve-mcp", help="Run the read-only Daylight MCP stdio server")
    ms.add_argument("--db", default=DB_DEFAULT, help=DB_HELP)

    a = p.parse_args(argv)
    if a.cmd == "crawl":
        from .crawl import crawl
        crawl(a.out, a.cache, a.tranco_id, a.top, a.max_systems, a.workers)
    elif a.cmd == "build":
        from .build import build, latest_snapshot
        build(a.snapshot or latest_snapshot("data/snapshot"), a.db, a.work, a.relate, a.rules)
    elif a.cmd == "serve-mcp":
        from .mcp_server import main as mcp_main
        mcp_main(a.db)
    else:
        from .queries import (
            explain_domain,
            graph_stats,
            open_db,
            resale_chain,
            reverse_claims,
            top_root_causes,
            verify_path,
        )

        try:
            db = open_db(a.db)
        except FileNotFoundError as e:
            p.exit(2, f"daylight: {e}\n")
        try:
            if a.cmd == "explain":
                out = explain_domain(db, a.site, limit=a.limit, include_clean=a.include_clean)
            elif a.cmd == "verify":
                out = verify_path(db, a.site, json.loads(a.schain))
            elif a.cmd == "top-causes":
                out = top_root_causes(db, limit=a.limit, include_known_patterns=a.include_known_patterns)
            elif a.cmd == "chains":
                out = resale_chain(db, a.site, max_depth=a.max_depth, limit=a.limit)
            elif a.cmd == "reverse-claims":
                out = reverse_claims(db, a.site, limit=a.limit)
            elif a.cmd == "stats":
                out = graph_stats(db)
            elif a.cmd == "viz":
                from .viz import write_domain_html
                rep = explain_domain(db, a.site, limit=a.limit, include_clean=True, include_reverse_claims=True)
                ch_res = resale_chain(db, a.site, max_depth=2, limit=12)
                if a.anonymise:
                    from .anonymise import Anonymiser
                    rep, ch_res = Anonymiser().apply(rep, ch_res)
                dest = a.out or f"data/viz/{rep.get('site', a.site)}.html"
                path = write_domain_html(dest, rep, chains=ch_res)
                out = {"site": rep.get("site"), "html": str(path), "counts": rep.get("counts")}
            else:
                raise SystemExit(f"Unknown command: {a.cmd}")
            if getattr(a, "anonymise", False) and a.cmd != "viz":
                from .anonymise import Anonymiser
                out = Anonymiser().apply(out)[0]
            print(json.dumps(out, indent=2))
        finally:
            db.close()


if __name__ == "__main__":
    main()
