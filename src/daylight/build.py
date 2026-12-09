"""Build the Relate graph from a committed snapshot (offline, deterministic).

Graph model
  (:Domain:Publisher {name, rank})          a crawled site with ads.txt / app-ads.txt
  (:Domain {name})                          any other domain: owners, managers, paid entities
  (:AdSystem {name, available})             an exchange / SSP named in ads.txt
  (:Account {key, system, seller_id, listed, seller_type, ...})   a seller account on an ad system

  (Publisher)-[:DECLARES {relationship, file, cert_id}]->(Account)   "this account may sell my ads"
  (Account)-[:ON]->(AdSystem)
  (Account)-[:PAID_TO]->(Domain)            sellers.json: the business that receives the money
  (Domain)-[:OWNED_BY]->(Domain)            ads.txt OWNERDOMAIN
  (Domain)-[:MANAGED_BY {country}]->(Domain)  ads.txt MANAGERDOMAIN
  (Domain)-[:RUNS]->(AdSystem)              a paid entity that is itself an ad system (resale chains)
"""
from __future__ import annotations

import csv
import glob
import gzip
import json
import os
import shutil
import subprocess

import relate

from .classify import enrich_graph
from .domains import registrable_domain
from .sellers import validate_sellers_url


def _rows(path):
    with gzip.open(path, "rt", encoding="utf-8") as f:
        for line in f:
            yield json.loads(line)


def latest_snapshot(root: str) -> str:
    snaps = sorted(d for d in glob.glob(os.path.join(root, "*")) if os.path.isdir(d))
    if not snaps:
        raise SystemExit(f"No snapshot found under {root}. Run `daylight crawl` first.")
    return snaps[-1]


def _csv(path, header, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(header)
        n = 0
        for r in rows:
            w.writerow(["" if v is None else v for v in r])
            n += 1
    return n


def build(snapshot: str, out_path: str, work_dir: str, relate_bin: str = "relate", rules_path: str | None = None) -> str:
    pubs = list(_rows(os.path.join(snapshot, "publishers.jsonl.gz")))
    decls = list(_rows(os.path.join(snapshot, "declarations.jsonl.gz")))
    sellers = list(_rows(os.path.join(snapshot, "sellers.jsonl.gz")))
    systems = list(_rows(os.path.join(snapshot, "systems.jsonl.gz")))
    manifest = json.load(open(os.path.join(snapshot, "manifest.json")))

    sys_meta: dict[str, dict] = {}
    for s in systems:
        avail = bool(s.get("available", False))
        reason = s.get("unavailable_reason")
        if avail and s.get("final_url"):
            ok, redir_reason = validate_sellers_url(s["system"], s["final_url"])
            if not ok:
                avail = False
                reason = redir_reason
        sys_meta[s["system"]] = {
            "available": avail,
            "unavailable_reason": reason,
            "references": s.get("references"),
            "sellers_total": s.get("sellers_total") if avail else None,
        }

    available = {k: v["available"] for k, v in sys_meta.items()}
    listed = {(s["system"], s["seller_id"]): s for s in sellers if available.get(s["system"], False)}

    # ---- nodes
    domains: dict[str, dict] = {}
    for p in pubs:
        domains[p["domain"]] = {"rank": p["rank"], "publisher": True}
    def dom(name):
        if name and name not in domains:
            domains[name] = {"rank": None, "publisher": False}
    for p in pubs:
        for o in p["owners"]:
            dom(o)
        for m in p["managers"]:
            dom(m["domain"])
    for s in sellers:
        dom(s["domain"])

    system_names = {d["system"] for d in decls} | {s["system"] for s in systems}
    # A subset snapshot (scripts/make_demo_snapshot.py) lists every ad system named in the full crawl,
    # so RUNS edges, and with them money trails, match the full store.
    seen_path = os.path.join(snapshot, "ad_systems_seen.json")
    if os.path.exists(seen_path):
        system_names |= set(json.load(open(seen_path)))
    accounts: dict[str, dict] = {}
    def acct(system, sid):
        key = f"{system}|{sid}"
        if key not in accounts:
            s = listed.get((system, sid))
            accounts[key] = {
                "system": system, "seller_id": sid,
                "listed": s is not None if available.get(system) else None,  # None = sellers.json not available
                "seller_type": s["seller_type"] if s else None,
                "seller_domain": s["domain"] if s else None,
                "confidential": s["is_confidential"] if s else None,
                "passthrough": s["is_passthrough"] if s else None,
                "seller_name": s.get("name") if s else None,
            }
        return key
    for d in decls:
        acct(d["system"], d["seller_id"])
    for s in sellers:
        if available.get(s["system"], False):
            acct(s["system"], s["seller_id"])

    os.makedirs(work_dir, exist_ok=True)
    W = lambda n: os.path.join(work_dir, n)
    counts = {}
    counts["Domain"] = _csv(
        W("domains.csv"),
        ["name:ID(Domain)", "reg", "rank:int", ":LABEL"],
        ((n, registrable_domain(n), v["rank"], "Publisher" if v["publisher"] else None) for n, v in sorted(domains.items())),
    )
    counts["AdSystem"] = _csv(
        W("systems.csv"),
        ["name:ID(AdSystem)", "available:boolean", "unavailable_reason", "references:int", "sellers_total:int"],
        ((n, available.get(n, False), sys_meta.get(n, {}).get("unavailable_reason"),
          sys_meta.get(n, {}).get("references"), sys_meta.get(n, {}).get("sellers_total")) for n in sorted(system_names)),
    )
    counts["Account"] = _csv(W("accounts.csv"),
                             ["key:ID(Account)", "system:string", "seller_id:string", "listed:boolean", "seller_type:string", "seller_domain:string",
                              "confidential:boolean", "passthrough:boolean", "seller_name:string"],
                             ((k, a["system"], a["seller_id"], a["listed"], a["seller_type"], a["seller_domain"], a["confidential"],
                               a["passthrough"], a["seller_name"]) for k, a in sorted(accounts.items())))

    # ---- relationships
    counts["DECLARES"] = _csv(W("declares.csv"), [":START_ID(Domain)", ":END_ID(Account)", "relationship", "file", "cert_id"],
                              ((d["domain"], f"{d['system']}|{d['seller_id']}", d["relationship"], d["file"], d["cert_id"] or None) for d in decls))
    counts["ON"] = _csv(W("on.csv"), [":START_ID(Account)", ":END_ID(AdSystem)"], ((k, a["system"]) for k, a in sorted(accounts.items())))
    counts["PAID_TO"] = _csv(W("paid_to.csv"), [":START_ID(Account)", ":END_ID(Domain)"],
                             ((k, a["seller_domain"]) for k, a in sorted(accounts.items()) if a["seller_domain"]))
    counts["OWNED_BY"] = _csv(W("owned_by.csv"), [":START_ID(Domain)", ":END_ID(Domain)"],
                              ((p["domain"], o) for p in pubs for o in p["owners"] if o != p["domain"]))
    counts["MANAGED_BY"] = _csv(W("managed_by.csv"), [":START_ID(Domain)", ":END_ID(Domain)", "country"],
                                ((p["domain"], m["domain"], m["country"] or None) for p in pubs for m in p["managers"]))
    counts["RUNS"] = _csv(W("runs.csv"), [":START_ID(Domain)", ":END_ID(AdSystem)"],
                          ((n, n) for n in sorted(domains) if n in system_names))

    root, ext = os.path.splitext(out_path)
    tmp = f"{root}.building{ext}"  # keep the .rl extension so relate builds a single-file bundle
    if os.path.exists(tmp):
        shutil.rmtree(tmp) if os.path.isdir(tmp) else os.remove(tmp)
    cmd = [relate_bin, "import", "--database", tmp, "--json",
           "--nodes", f"Domain={W('domains.csv')}", "--nodes", f"AdSystem={W('systems.csv')}", "--nodes", f"Account={W('accounts.csv')}"]
    for t in ("DECLARES", "ON", "PAID_TO", "OWNED_BY", "MANAGED_BY", "RUNS"):
        if counts[t] > 0:
            cmd += ["--relationships", f"{t}={W(t.lower() + '.csv')}"]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        raise SystemExit(f"relate import failed:\n{res.stdout}\n{res.stderr}")

    db = relate.connect(tmp)
    try:
        db.execute("CREATE INDEX publisher_name IF NOT EXISTS FOR (p:Publisher) ON (p.name)")
        db.execute("CREATE INDEX domain_reg IF NOT EXISTS FOR (d:Domain) ON (d.reg)")
        db.commit()
        class_rows = enrich_graph(db, rules_path=rules_path)
    finally:
        db.close()

    # Compact WAL/delta segments created by classification SET updates back into a minimal .rl bundle.
    compacted = f"{root}.compacted{ext}"
    if os.path.exists(compacted):
        shutil.rmtree(compacted) if os.path.isdir(compacted) else os.remove(compacted)
    clone_res = subprocess.run([relate_bin, "clone", tmp, compacted], capture_output=True, text=True)
    if clone_res.returncode != 0:
        raise SystemExit(f"relate clone compaction failed:\n{clone_res.stdout}\n{clone_res.stderr}")
    shutil.rmtree(tmp) if os.path.isdir(tmp) else os.remove(tmp)

    if os.path.exists(out_path):
        shutil.rmtree(out_path) if os.path.isdir(out_path) else os.remove(out_path)
    os.replace(compacted, out_path)
    json.dump({"snapshot": os.path.basename(snapshot), "manifest": manifest, "counts": counts,
               "classification": class_rows},
              open(os.path.join(work_dir, "build-report.json"), "w"), indent=2)
    size = os.path.getsize(out_path) / 1e6
    print(f"[build] {out_path} built from snapshot {os.path.basename(snapshot)}: {counts}  ({size:.1f} MB)")
    print(f"[build] classification enrichment: {class_rows}")
    return out_path
