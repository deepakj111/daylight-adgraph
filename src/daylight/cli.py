"""daylight command line."""
from __future__ import annotations

import argparse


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

    b = sub.add_parser("build", help="Build the Relate graph (single .rl file) from a committed snapshot, offline")
    b.add_argument("--snapshot", default=None, help="Snapshot directory (default: latest under data/snapshot)")
    b.add_argument("--db", default="data/daylight.rl")
    b.add_argument("--work", default="data/build")
    b.add_argument("--relate", default="relate", help="Path to the relate CLI")

    a = p.parse_args(argv)
    if a.cmd == "crawl":
        from .crawl import crawl
        crawl(a.out, a.cache, a.tranco_id, a.top, a.max_systems, a.workers)
    elif a.cmd == "build":
        from .build import build, latest_snapshot
        build(a.snapshot or latest_snapshot("data/snapshot"), a.db, a.work, a.relate)


if __name__ == "__main__":
    main()
