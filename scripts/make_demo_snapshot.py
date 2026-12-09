"""Cut a small demo snapshot out of the full one, so judges can try Daylight in seconds.

The demo snapshot keeps:
  - a fixed list of publishers: the sites used in the README and video, a few large news sites,
    and every validation-sample site with at most MAX_LINES declarations (all eight classes still appear);
  - all of their ads.txt / app-ads.txt declarations;
  - every sellers.json entry they declare, plus every entry paid to one of their own, owner or
    manager domains, or to a business that runs an exchange (needed for money trails);
  - all ad-system metadata unchanged (availability, sellers_total), and the names of every ad system
    seen in the full crawl (ad_systems_seen.json), so classes and RUNS edges match the full store.

Usage:
  python scripts/make_demo_snapshot.py            # writes data/demo/snapshot/2026-12-08/
  daylight build --snapshot data/demo/snapshot/2026-12-08 --db data/daylight-demo.rl --work data/build/demo

Per-site results in the demo store match the full store for these sites' own lines (classes depend
only on the site's declarations, its owner/manager records and the exchange's sellers.json). Graph-wide
roll-ups (stats, top causes, reverse claims) cover only the demo sites.
"""
from __future__ import annotations

import gzip
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from daylight.domains import registrable_domain  # noqa: E402

SNAP = "2026-12-08"
SRC = ROOT / "data" / "snapshot" / SNAP
DST = ROOT / "data" / "demo" / "snapshot" / SNAP

DEMO_SITES = [
    # used in README / video
    "bbc.co.uk", "bbc.com", "cnn.com",
    # large English-language news and media sites
    "theguardian.com", "nytimes.com", "forbes.com", "reuters.com", "wsj.com", "espn.com", "weather.com", "imdb.com",
]
MAX_LINES = 3000  # keeps the demo store small; drops the few validation sites with very large files


def _read(name):
    with gzip.open(SRC / name, "rt", encoding="utf-8") as f:
        return [json.loads(line) for line in f]


def _write(name, rows):
    with gzip.open(DST / name, "wt", encoding="utf-8", compresslevel=9) as f:
        for r in rows:
            f.write(json.dumps(r, sort_keys=True, ensure_ascii=False) + "\n")


def main() -> None:
    all_decls = _read("declarations.jsonl.gz")
    lines: dict[str, int] = {}
    for d in all_decls:
        lines[d["domain"]] = lines.get(d["domain"], 0) + 1
    validation = json.load(open(ROOT / "validation" / "sample_blind.json"))
    sites = set(DEMO_SITES) | {r["site"] for r in validation if lines.get(r["site"], 0) <= MAX_LINES}

    pubs = [p for p in _read("publishers.jsonl.gz") if p["domain"] in sites]
    missing = sites - {p["domain"] for p in pubs}
    if missing:
        raise SystemExit(f"not in snapshot: {sorted(missing)}")
    decls = [d for d in all_decls if d["domain"] in sites]
    systems_seen = sorted({d["system"] for d in all_decls})
    del all_decls
    systems = _read("systems.jsonl.gz")

    declared = {(d["system"], d["seller_id"]) for d in decls}
    regs = set()
    for p in pubs:
        regs.add(registrable_domain(p["domain"]))
        regs.update(registrable_domain(o) for o in p["owners"])
        regs.update(registrable_domain(m["domain"]) for m in p["managers"])
    # businesses that run an exchange: the hops a money trail can pass through
    regs.update(registrable_domain(s["system"]) for s in systems)
    regs.discard(None)

    sellers = [s for s in _read("sellers.jsonl.gz")
               if (s["system"], s["seller_id"]) in declared or registrable_domain(s["domain"] or "") in regs]

    os.makedirs(DST, exist_ok=True)
    _write("publishers.jsonl.gz", pubs)
    _write("declarations.jsonl.gz", decls)
    _write("sellers.jsonl.gz", sellers)
    _write("systems.jsonl.gz", systems)
    json.dump(systems_seen, open(DST / "ad_systems_seen.json", "w"), indent=0)
    manifest = json.load(open(SRC / "manifest.json"))
    manifest["demo_subset"] = {
        "of_snapshot": SNAP,
        "made_by": "scripts/make_demo_snapshot.py",
        "publishers": len(pubs), "declarations": len(decls), "sellers": len(sellers), "systems": len(systems),
        "sites": sorted(sites),
    }
    json.dump(manifest, open(DST / "manifest.json", "w"), indent=2, sort_keys=True)
    print(f"[demo] {DST}: {len(pubs)} publishers, {len(decls)} declarations, {len(sellers)} sellers, {len(systems)} systems")


if __name__ == "__main__":
    main()
