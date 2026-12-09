"""Polite, reproducible crawler for ads.txt, app-ads.txt and sellers.json.

Only the public, standard endpoints that the IAB specs publish for machine readers are fetched:
  https://<publisher>/ads.txt, https://<publisher>/app-ads.txt, https://<ad system>/sellers.json
Each host is contacted at most a few times, with a generic user agent and short timeouts.

Output is a dated, normalised snapshot (gzipped JSONL) that is committed to the repo, so the
graph can be rebuilt offline by anyone without re-crawling.
"""
from __future__ import annotations

import collections
import concurrent.futures as cf
import csv
import datetime as dt
import gzip
import hashlib
import io
import json
import os
import time
import urllib.request

from . import adstxt
from .sellers import normalise_seller, sellers_urls, validate_sellers_url

UA = "Mozilla/5.0 (compatible; DaylightAdsTxtResearch/0.1; open-source ads.txt research crawler)"


def _get(url: str, timeout: float, max_bytes: int, deadline: float | None = None) -> tuple[str, bytes]:
    """`timeout` bounds each socket operation; `deadline` bounds the whole fetch, because a server that
    trickles bytes never trips a per-read timeout. Reads in chunks and gives up once the deadline passes."""
    deadline = deadline or timeout * 3
    t_end = time.monotonic() + deadline
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/plain, application/json, */*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        buf = bytearray()
        while len(buf) <= max_bytes:
            chunk = r.read(65536)
            if not chunk:
                break
            buf += chunk
            if time.monotonic() > t_end:
                raise TimeoutError(f"{url}: exceeded {deadline:.0f}s total")
        return r.geturl(), bytes(buf[: max_bytes + 1])


def _decode(b: bytes) -> str:
    try:
        return b.decode("utf-8")
    except UnicodeDecodeError:
        return b.decode("latin-1")


def tranco(list_id: str, n: int, cache_dir: str) -> list[tuple[int, str]]:
    path = os.path.join(cache_dir, f"tranco-{list_id}-{n}.csv")
    if not os.path.exists(path):
        _, b = _get(f"https://tranco-list.eu/download/{list_id}/{n}", 120, 200_000_000)
        os.makedirs(cache_dir, exist_ok=True)
        open(path, "wb").write(b)
    rows = csv.reader(io.StringIO(open(path, encoding="utf-8").read()))
    return [(int(r[0]), r[1].strip().lower()) for r in rows if len(r) >= 2 and r[0].isdigit()]


def fetch_adstxt(domain: str, kind: str, cache_dir: str) -> dict | None:
    """kind is 'ads' or 'app-ads'. Returns {'final_url', 'text'} or None. Cached on disk."""
    cpath = os.path.join(cache_dir, kind, domain + ".json")
    if os.path.exists(cpath):
        cached = json.load(open(cpath))
        return cached or None
    result = None
    for url in (f"https://{domain}/{kind}.txt", f"https://www.{domain}/{kind}.txt", f"http://{domain}/{kind}.txt"):
        try:
            final, b = _get(url, 10, 5_000_000)
        except Exception:
            continue
        text = _decode(b)
        if adstxt.looks_like_html(text):
            continue
        parsed = adstxt.parse(text)
        if parsed.records or parsed.variables:
            result = {"final_url": final, "text": text}
            break
    os.makedirs(os.path.dirname(cpath), exist_ok=True)
    json.dump(result or {}, open(cpath, "w"))
    return result


def fetch_sellers(system: str, cache_dir: str) -> dict:
    cpath = os.path.join(cache_dir, "sellers", system + ".json.gz")
    if os.path.exists(cpath):
        with gzip.open(cpath, "rt") as f:
            cached = json.load(f)
        if cached:
            return cached
    result = None
    last_reason = "unavailable"
    for url in sellers_urls(system):
        try:
            final, b = _get(url, 30, 600_000_000, deadline=900)
            text = _decode(b)
            if adstxt.looks_like_html(text):
                last_reason = "html_or_bot_challenge"
                continue
            doc = json.loads(text)
            if isinstance(doc, dict) and isinstance(doc.get("sellers"), list):
                result = {"final_url": final, "sha256": hashlib.sha256(b).hexdigest(), "doc": doc}
                break
            last_reason = "invalid_sellers_json"
        except Exception as e:
            last_reason = f"{type(e).__name__}:{str(e)[:80]}"
            continue
    if result:  # never cache a failure: sellers.json outages are usually transient, so retry on the next run
        os.makedirs(os.path.dirname(cpath), exist_ok=True)
        with gzip.open(cpath, "wt") as f:
            json.dump(result, f)
        return result
    return {"error": last_reason}


def _write_jsonl_gz(path: str, rows) -> int:
    n = 0
    with gzip.open(path, "wt", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n")
            n += 1
    return n


def crawl(out_root: str, cache_dir: str, list_id: str, top_n: int, max_systems: int, workers: int = 48) -> str:
    t0 = time.time()
    domains = tranco(list_id, top_n, cache_dir)
    print(f"[crawl] Tranco list {list_id}: {len(domains)} domains")

    pubs: dict[str, dict] = {}

    def one(item):
        rank, d = item
        return rank, d, fetch_adstxt(d, "ads", cache_dir), fetch_adstxt(d, "app-ads", cache_dir)

    with cf.ThreadPoolExecutor(workers) as ex:  # as_completed: one slow host can't stall the progress log
        for i, fut in enumerate(cf.as_completed([ex.submit(one, x) for x in domains]), 1):
            rank, d, ads, app = fut.result()
            if ads or app:
                pubs[d] = {"rank": rank, "ads": ads, "app-ads": app}
            if i % 1000 == 0:
                print(f"[crawl] {i}/{len(domains)} domains checked, {len(pubs)} with ads.txt/app-ads.txt ({time.time()-t0:.0f}s)")

    publishers, declarations = [], []
    system_lines = collections.Counter()
    for d, p in sorted(pubs.items(), key=lambda kv: kv[1]["rank"]):
        row = {"domain": d, "rank": p["rank"], "owners": [], "managers": [], "files": []}
        for kind in ("ads", "app-ads"):
            f = p[kind]
            if not f:
                continue
            parsed = adstxt.parse(f["text"])
            row["files"].append({"kind": kind, "final_url": f["final_url"], "records": len(parsed.records),
                                 "invalid_lines": parsed.invalid_lines})
            row["owners"] = sorted(set(row["owners"]) | set(parsed.owners()))
            row["managers"] = sorted({json.dumps(m, sort_keys=True) for m in parsed.managers()} | set(row["managers"]))
            seen = set()
            for r in parsed.records:
                key = (r.ad_system, r.seller_id, r.relationship)
                if key in seen:
                    continue
                seen.add(key)
                system_lines[r.ad_system] += 1
                declarations.append({"domain": d, "file": kind, "system": r.ad_system, "seller_id": r.seller_id,
                                     "relationship": r.relationship, "cert_id": r.cert_id})
        row["managers"] = [json.loads(m) for m in row["managers"]]
        publishers.append(row)
    print(f"[crawl] {len(publishers)} publishers, {len(declarations)} declarations, {len(system_lines)} ad systems")

    # sellers.json: most-referenced ad systems first; then intermediaries that are themselves ad systems (resale chains).
    wanted = [s for s, _ in system_lines.most_common(max_systems)]
    systems: dict[str, dict] = {}

    def load(batch):
        with cf.ThreadPoolExecutor(12) as ex:
            for s, res in zip(batch, ex.map(lambda s: fetch_sellers(s, cache_dir), batch)):
                if "doc" in res:
                    ok, redir_reason = validate_sellers_url(s, res.get("final_url"))
                    if ok:
                        systems[s] = res
                        status = f"{len(res['doc']['sellers'])} sellers"
                    else:
                        systems[s] = {"error": redir_reason, "final_url": res.get("final_url")}
                        status = f"rejected ({redir_reason})"
                else:
                    systems[s] = res
                    status = f"unavailable ({res.get('error', 'unknown')})"
                print(f"[sellers] {s:32s} refs={system_lines[s]:6d}  {status}")

    load(wanted)
    chain = collections.Counter()
    for s, res in systems.items():
        for e in (res.get("doc") or {}).get("sellers", []) if res else []:
            if str(e.get("seller_type", "")).upper() in ("INTERMEDIARY", "BOTH"):
                dom = adstxt.norm_domain(e.get("domain"))
                if dom in system_lines and dom not in systems:
                    chain[dom] += 1
    extra = [s for s, _ in chain.most_common(max_systems // 2)]
    print(f"[sellers] second pass: {len(extra)} intermediary ad systems for resale chains")
    load(extra)

    # Keep only what the graph needs: referenced seller IDs, claims on crawled publishers, and resellers.
    referenced = {(x["system"], x["seller_id"]) for x in declarations}
    crawled = set(pubs)
    seller_rows, system_rows, by_hash = [], [], collections.defaultdict(list)
    for s, res in sorted(systems.items()):
        if "doc" not in res:
            row = {"system": s, "available": False, "references": system_lines[s],
                   "unavailable_reason": res.get("error", "unavailable")}
            if res.get("final_url"):
                row["final_url"] = res["final_url"]
            system_rows.append(row)
            continue
        doc = res["doc"]
        by_hash[res["sha256"]].append(s)
        kept = 0
        for raw in doc.get("sellers", []):
            n = normalise_seller(s, raw)
            if not n:
                continue
            if (s, n["seller_id"]) in referenced or n["domain"] in crawled or n["seller_type"] in ("INTERMEDIARY", "BOTH"):
                seller_rows.append(n)
                kept += 1
        system_rows.append({"system": s, "available": True, "references": system_lines[s], "final_url": res["final_url"],
                            "sha256": res["sha256"], "sellers_total": len(doc.get("sellers", [])), "sellers_kept": kept,
                            "version": str(doc.get("version", "")), "identifiers": doc.get("identifiers", [])})
    for row in system_rows:
        twins = [x for x in by_hash.get(row.get("sha256", ""), []) if x != row["system"]]
        if twins:
            row["same_file_as"] = twins

    day = dt.date.today().isoformat()
    out = os.path.join(out_root, day)
    os.makedirs(out, exist_ok=True)
    counts = {
        "publishers": _write_jsonl_gz(os.path.join(out, "publishers.jsonl.gz"), publishers),
        "declarations": _write_jsonl_gz(os.path.join(out, "declarations.jsonl.gz"), declarations),
        "sellers": _write_jsonl_gz(os.path.join(out, "sellers.jsonl.gz"), seller_rows),
        "systems": _write_jsonl_gz(os.path.join(out, "systems.jsonl.gz"), system_rows),
        "systems_available": sum(1 for r in system_rows if r.get("available")),
        "systems_unavailable": sum(1 for r in system_rows if not r.get("available")),
    }
    manifest = {"snapshot_date": day, "tranco_list_id": list_id, "tranco_top_n": top_n,
                "tranco_citation": f"https://tranco-list.eu/list/{list_id}", "user_agent": UA,
                "counts": counts, "crawl_seconds": round(time.time() - t0)}
    json.dump(manifest, open(os.path.join(out, "manifest.json"), "w"), indent=2)
    print(f"[crawl] snapshot written to {out}: {counts}")
    return out
