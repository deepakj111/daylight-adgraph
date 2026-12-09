"""Stratified random validation sampler and scorer against raw cached ads.txt and sellers.json.

Usage:
  python scripts/validate_sample.py sample --per-class 15 --seed 42
  python scripts/validate_sample.py score
"""
from __future__ import annotations

import argparse
import gzip
import json
import math
import random
from collections import defaultdict
from pathlib import Path

from daylight.adstxt import norm_domain
from daylight.classify import CLASS_NAMES
from daylight.queries import open_db

VALIDATION_DIR = Path(__file__).resolve().parents[1] / "validation"


def _load_raw_ads_context(cache_dir: Path, domain: str, file_kind: str, system: str, seller_id: str) -> dict:
    from daylight.adstxt import parse as parse_adstxt

    matched_lines = []
    owners = []
    managers = []
    final_url = None
    for kind in ("ads", "app-ads"):
        p = cache_dir / kind / f"{domain}.json"
        if not p.exists():
            continue
        doc = json.loads(p.read_text(encoding="utf-8"))
        if kind == file_kind:
            final_url = doc.get("final_url")
        for raw in doc.get("text", "").splitlines():
            stripped = raw.strip()
            up = stripped.upper()
            if up.startswith("OWNERDOMAIN="):
                owners.append(stripped)
            elif up.startswith("MANAGERDOMAIN="):
                managers.append(stripped)
            elif kind == file_kind:
                parsed = parse_adstxt(raw)
                if any(r.ad_system == system and r.seller_id == seller_id and r.relationship == "DIRECT" for r in parsed.records):
                    matched_lines.append(stripped)
    return {
        "final_url": final_url,
        "raw_lines": matched_lines[:5],
        "owners": sorted(set(owners)),
        "managers": sorted(set(managers)),
    }


def _load_raw_seller(cache_dir: Path, system: str, seller_id: str) -> dict:
    p = cache_dir / "sellers" / f"{system}.json.gz"
    if not p.exists():
        return {"cache_present": False}
    with gzip.open(p, "rt", encoding="utf-8") as f:
        doc = json.load(f)
    sellers = (doc.get("doc") or {}).get("sellers", [])
    matches = [s for s in sellers if str(s.get("seller_id", "")).strip() == seller_id]
    # Scrub personal names on PUBLISHER entries before saving to disk
    safe_matches = []
    for m in matches[:3]:
        item = {k: v for k, v in m.items() if k != "name" or str(m.get("seller_type", "")).upper() in ("INTERMEDIARY", "BOTH")}
        safe_matches.append(item)
    return {
        "cache_present": True,
        "final_url": doc.get("final_url"),
        "matches": safe_matches,
    }


def generate_sample(db_path: str, cache_dir: str, per_class: int, seed: int) -> None:
    rng = random.Random(seed)
    db = open_db(db_path)
    cache = Path(cache_dir)
    sampled: list[dict] = []
    try:
        sys_rows = db.execute(
            "MATCH (s:AdSystem) RETURN s.name AS name, s.available AS available, s.unavailable_reason AS reason"
        ).fetchall()
        sys_info = {r["name"]: dict(r) for r in sys_rows}

        for cls in CLASS_NAMES:
            rows = db.execute(
                """
                MATCH (p:Publisher)-[d:DECLARES {relationship: 'DIRECT', class: $cls}]->(a:Account)
                RETURN p.name AS site, d.file AS file, a.system AS system,
                       a.seller_id AS seller_id, d.class AS predicted_class, d.pattern AS predicted_pattern
                """,
                {"cls": cls},
            ).fetchall()
            pool = [dict(r) for r in rows]
            pool.sort(key=lambda x: (x["site"], x["system"], x["seller_id"], x["file"]))
            k = min(per_class, len(pool))
            chosen = rng.sample(pool, k)
            for item in chosen:
                smeta = sys_info.get(item["system"], {})
                item["system_available"] = smeta.get("available")
                item["unavailable_reason"] = smeta.get("reason")
                sampled.append(item)
    finally:
        db.close()

    rng.shuffle(sampled)
    VALIDATION_DIR.mkdir(parents=True, exist_ok=True)
    blind_rows = []
    expected_rows = []
    for idx, item in enumerate(sampled, 1):
        ads_ctx = _load_raw_ads_context(cache, item["site"], item["file"], item["system"], item["seller_id"])
        seller_ctx = _load_raw_seller(cache, item["system"], item["seller_id"])
        base = {
            "id": idx,
            "site": item["site"],
            "file": item["file"],
            "system": item["system"],
            "seller_id": item["seller_id"],
            "raw_ads_txt": ads_ctx,
            "raw_sellers_json": seller_ctx,
            "system_available_in_graph": item["system_available"],
            "unavailable_reason": item["unavailable_reason"],
            "hand_label": None,
            "notes": "",
        }
        blind_rows.append(base)
        expected_rows.append({
            **base,
            "predicted_class": item["predicted_class"],
            "predicted_pattern": item["predicted_pattern"],
        })

    (VALIDATION_DIR / "sample_blind.json").write_text(json.dumps(blind_rows, indent=2), encoding="utf-8")
    (VALIDATION_DIR / "sample_expected.json").write_text(json.dumps(expected_rows, indent=2), encoding="utf-8")
    print(f"Wrote {len(blind_rows)} stratified sample items ({per_class} target per class, seed={seed}) to {VALIDATION_DIR}")


def repredict(db_path: str) -> None:
    """Refresh predicted classes for the existing sample from the current graph (e.g. after a rule change).
    The sampled lines and the blind hand labels are kept; only predictions change."""
    expected = json.loads((VALIDATION_DIR / "sample_expected.json").read_text(encoding="utf-8"))
    db = open_db(db_path)
    changed = 0
    try:
        for r in expected:
            row = db.execute(
                """
                MATCH (:Publisher {name: $site})-[d:DECLARES {relationship: 'DIRECT', file: $file}]->(:Account {key: $key})
                RETURN d.class AS cls, d.pattern AS pat LIMIT 1
                """,
                {"site": r["site"], "file": r["file"], "key": f"{r['system']}|{r['seller_id']}"},
            ).fetchall()
            if not row:
                raise SystemExit(f"Sample line {r['id']} not found in graph")
            if (row[0]["cls"], row[0]["pat"]) != (r["predicted_class"], r.get("predicted_pattern")):
                changed += 1
            r["predicted_class"], r["predicted_pattern"] = row[0]["cls"], row[0]["pat"]
    finally:
        db.close()
    (VALIDATION_DIR / "sample_expected.json").write_text(json.dumps(expected, indent=2), encoding="utf-8")
    print(f"Refreshed predictions for {len(expected)} lines ({changed} changed)")


def score_sample() -> dict:
    blind = json.loads((VALIDATION_DIR / "sample_blind.json").read_text(encoding="utf-8"))
    expected = json.loads((VALIDATION_DIR / "sample_expected.json").read_text(encoding="utf-8"))
    exp_by_id = {r["id"]: r for r in expected}

    labeled = [r for r in blind if r.get("hand_label")]
    if not labeled:
        raise SystemExit("No hand_label entries filled in validation/sample_blind.json yet.")

    agree = 0
    per_class = defaultdict(lambda: {"tp": 0, "fp": 0, "fn": 0, "total_pred": 0})
    mismatches = []
    for r in labeled:
        pred = exp_by_id[r["id"]]["predicted_class"]
        gold = r["hand_label"]
        per_class[pred]["total_pred"] += 1
        if pred == gold:
            agree += 1
            per_class[pred]["tp"] += 1
        else:
            per_class[pred]["fp"] += 1
            per_class[gold]["fn"] += 1
            mismatches.append({"id": r["id"], "site": r["site"], "system": r["system"], "seller_id": r["seller_id"],
                               "predicted": pred, "hand_label": gold, "notes": r.get("notes", "")})

    n = len(labeled)
    p = agree / n
    # Wilson score interval: unlike the normal approximation it stays valid near 100% agreement.
    z = 1.96
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    summary = {
        "n": n,
        "agreements": agree,
        "accuracy": round(p, 4),
        "ci_95_method": "wilson",
        "ci_95_range": [round(centre - half, 4), round(centre + half, 4)],
        "per_class": {
            k: {
                **v,
                "precision": round(v["tp"] / v["total_pred"], 4) if v["total_pred"] else None,
            }
            for k, v in sorted(per_class.items())
        },
        "mismatches": mismatches,
    }
    (VALIDATION_DIR / "score_report.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))
    return summary


def main() -> None:
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("sample")
    s.add_argument("--db", default="data/daylight.rl")
    s.add_argument("--cache", default="data/cache")
    s.add_argument("--per-class", type=int, default=15)
    s.add_argument("--seed", type=int, default=42)
    rp = sub.add_parser("repredict")
    rp.add_argument("--db", default="data/daylight.rl")
    sub.add_parser("score")
    a = p.parse_args()
    if a.cmd == "sample":
        generate_sample(a.db, a.cache, a.per_class, a.seed)
    elif a.cmd == "repredict":
        repredict(a.db)
    else:
        score_sample()


if __name__ == "__main__":
    main()
