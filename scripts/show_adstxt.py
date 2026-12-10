"""Print a site's ads.txt / app-ads.txt declarations from the committed snapshot, in ads.txt form.

Usage: python scripts/show_adstxt.py bbc.co.uk [snapshot_dir]
"""
import gzip
import json
import sys
from pathlib import Path

site = sys.argv[1]
snapshot = Path(sys.argv[2]) if len(sys.argv) > 2 else Path(__file__).resolve().parent.parent / "data/snapshot/2026-12-08"
with gzip.open(snapshot / "declarations.jsonl.gz", "rt") as f:
    for d in map(json.loads, f):
        if d["domain"] == site:
            print(", ".join(x for x in (d["system"], d["seller_id"], d["relationship"], d["cert_id"]) if x))
