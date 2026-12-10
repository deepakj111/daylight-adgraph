"""Read-only Cypher query engine for Daylight's Relate graph."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import relate

from .adstxt import norm_domain
from .classify import CLASS_NAMES, citation_urls, load_rules
from .domains import registrable_domain

_SEVERITY = {
    "unexplained": 0,
    "vendor_declared_direct": 1,
    "id_missing": 2,
    "known_pattern": 3,
    "manager_explained": 4,
    "owner_explained": 5,
    "cant_check": 6,
    "clean": 7,
}


def open_db(db_path: str | Path = "data/daylight.rl", timeout_secs: float = 60.0) -> relate.Connection:
    """Open a Relate store in read-only mode."""
    if not Path(db_path).exists():
        raise FileNotFoundError(
            f"Relate store not found: {db_path}. Run from the repo folder, or pass --db / set DAYLIGHT_DB "
            "to the store's path (data/daylight.rl, or data/daylight-demo.rl for the small demo store)."
        )
    conn = relate.connect(str(db_path), read_only=True)
    try:
        conn.statement_timeout = timeout_secs
    except Exception:
        pass
    return conn


def _resolve_publisher(db: relate.Connection, site: str) -> dict[str, Any] | None:
    norm = norm_domain(site)
    if not norm:
        return None
    rows = db.execute(
        "MATCH (p:Publisher {name: $name}) RETURN p.name AS name, p.reg AS reg, p.rank AS rank LIMIT 1",
        {"name": norm},
    ).fetchall()
    if rows:
        return dict(rows[0])
    reg = registrable_domain(norm)
    rows = db.execute(
        "MATCH (p:Publisher {reg: $reg}) RETURN p.name AS name, p.reg AS reg, p.rank AS rank ORDER BY p.rank ASC LIMIT 1",
        {"reg": reg},
    ).fetchall()
    return dict(rows[0]) if rows else None


def _evidence_for_row(pub_name: str, row: dict[str, Any], citations: dict[str, str]) -> list[str]:
    cls = row["class"]
    sys_name = row["system"]
    acct_key = f"{sys_name}|{row['seller_id']}"
    ev = [f"{pub_name} -DECLARES(DIRECT, {row['file']})-> {acct_key}"]
    if cls == "cant_check":
        if not row.get("available"):
            reason = row.get("unavailable_reason") or "sellers.json unavailable"
            ev.append(f"{sys_name} ({reason})")
        elif row.get("confidential"):
            ev.append(f"{acct_key} -ON-> {sys_name} (is_confidential=true)")
        else:
            ev.append(f"{acct_key} -ON-> {sys_name} (status unknown)")
        return ev
    if cls == "id_missing":
        ev.append(f"{acct_key} not found in {sys_name} sellers.json")
        if row.get("pattern") in citations:
            ev.append(f"pattern:{row['pattern']} ({citations[row['pattern']]})")
        return ev
    paid = row.get("paid_domain")
    if paid:
        ev.append(f"{acct_key} -PAID_TO-> {paid} (seller_type={row.get('seller_type')})")
    if cls == "owner_explained":
        ev.append(f"{pub_name} -OWNED_BY-> {row.get('owner_domain') or paid}")
    elif cls == "manager_explained":
        ev.append(f"{pub_name} -MANAGED_BY-> {row.get('manager_domain') or paid}")
    elif cls == "known_pattern" and row.get("pattern") in citations:
        ev.append(f"pattern:{row['pattern']} ({citations[row['pattern']]})")
    return ev


def explain_domain(
    db: relate.Connection,
    site: str,
    limit: int = 50,
    include_clean: bool = False,
    include_reverse_claims: bool = False,
    rules_path: str | Path | None = None,
) -> dict[str, Any]:
    """Return a classified DIRECT money map with graph evidence paths for one publisher."""
    pub = _resolve_publisher(db, site)
    if not pub:
        return {"site": norm_domain(site), "found": False, "error": "Publisher not found in snapshot"}

    name = pub["name"]
    rules = load_rules(rules_path)
    citations = citation_urls(rules)

    owners = [
        r["owner"]
        for r in db.execute(
            "MATCH (:Publisher {name: $n})-[:OWNED_BY]->(o:Domain) RETURN o.name AS owner ORDER BY owner",
            {"n": name},
        ).fetchall()
    ]
    managers = [
        {"domain": r["manager"], "country": r["country"]}
        for r in db.execute(
            "MATCH (:Publisher {name: $n})-[m:MANAGED_BY]->(d:Domain) RETURN d.name AS manager, m.country AS country ORDER BY manager",
            {"n": name},
        ).fetchall()
    ]
    rel_counts = {
        r["rel"]: r["n"]
        for r in db.execute(
            "MATCH (:Publisher {name: $n})-[d:DECLARES]->() RETURN d.relationship AS rel, count(*) AS n",
            {"n": name},
        ).fetchall()
    }
    class_rows = db.execute(
        """
        MATCH (:Publisher {name: $n})-[d:DECLARES {relationship: 'DIRECT'}]->()
        RETURN coalesce(d.class, 'unclassified') AS cls, count(*) AS n
        """,
        {"n": name},
    ).fetchall()
    counts = {c: 0 for c in CLASS_NAMES}
    for r in class_rows:
        counts[r["cls"]] = counts.get(r["cls"], 0) + r["n"]

    where_clause = "" if include_clean else "WHERE coalesce(d.class, 'unclassified') <> 'clean'"
    raw_lines = db.execute(
        f"""
        MATCH (p:Publisher {{name: $n}})-[d:DECLARES {{relationship: 'DIRECT'}}]->(a:Account)-[:ON]->(s:AdSystem)
        {where_clause}
        OPTIONAL MATCH (a)-[:PAID_TO]->(paid:Domain)
        OPTIONAL MATCH (p)-[:OWNED_BY]->(o:Domain) WHERE paid IS NOT NULL AND o.reg = paid.reg
        WITH p, d, a, s, paid, min(o.name) AS owner_domain
        OPTIONAL MATCH (p)-[:MANAGED_BY]->(m:Domain) WHERE paid IS NOT NULL AND m.reg = paid.reg
        WITH d, a, s, paid, owner_domain, min(m.name) AS manager_domain
        RETURN a.system AS system, a.seller_id AS seller_id, d.file AS file, d.cert_id AS cert_id,
               coalesce(d.class, 'unclassified') AS class, d.pattern AS pattern,
               a.listed AS listed, a.seller_type AS seller_type, a.seller_name AS seller_name,
               a.confidential AS confidential, s.available AS available, s.unavailable_reason AS unavailable_reason,
               paid.name AS paid_domain, owner_domain, manager_domain
        """,
        {"n": name},
    ).fetchall()

    lines = []
    for r in raw_lines:
        row = dict(r)
        row["evidence"] = _evidence_for_row(name, row, citations)
        lines.append(row)
    lines.sort(key=lambda x: (_SEVERITY.get(x["class"], 99), x["system"], x["seller_id"]))

    rev = reverse_claims(db, name, limit=10) if include_reverse_claims else None
    out: dict[str, Any] = {
        "site": name,
        "reg": pub["reg"],
        "rank": pub["rank"],
        "found": True,
        "owners": owners,
        "managers": managers,
        "declarations_total": sum(rel_counts.values()),
        "direct_total": rel_counts.get("DIRECT", 0),
        "reseller_total": rel_counts.get("RESELLER", 0),
        "counts": counts,
        "lines": lines[:limit],
        "lines_returned": min(len(lines), limit),
        "lines_matching": len(lines),
    }
    if rev is not None:
        out["reverse_claims_sample"] = rev["claims"]
        out["reverse_claims_total"] = rev["total_found"]
    return out


def verify_path(
    db: relate.Connection,
    site: str,
    schain: list[dict[str, Any]],
    rules_path: str | Path | None = None,
) -> dict[str, Any]:
    """Verify an OpenRTB SupplyChain (schain) hop by hop against the graph.

    Node order follows the OpenRTB SupplyChain spec: node 0 is the seller account of the inventory's
    owner (it should be in the site's ads.txt and paid to the site, its owner or its manager); every
    later node is the account through which that exchange pays the business that runs the *previous*
    node's exchange, so its paid domain must run (or share a registrable domain with) the previous `asi`.
    """
    pub = _resolve_publisher(db, site)
    if not pub:
        return {"site": norm_domain(site), "found": False, "verdict": "unknown_publisher", "hops": []}

    pub_name = pub["name"]
    pub_reg = pub["reg"]
    rules = load_rules(rules_path)
    citations = citation_urls(rules)

    hops_out: list[dict[str, Any]] = []
    prev_asi: str | None = None

    for idx, node in enumerate(schain):
        asi = norm_domain(node.get("asi") or node.get("system"))
        sid = str(node.get("sid") or node.get("seller_id") or "").strip()
        hp = node.get("hp")
        key = f"{asi}|{sid}"

        rows = db.execute(
            """
            MATCH (a:Account {key: $key})-[:ON]->(s:AdSystem)
            OPTIONAL MATCH (a)-[:PAID_TO]->(paid:Domain)
            RETURN a.listed AS listed, a.seller_type AS seller_type, a.seller_name AS seller_name,
                   a.confidential AS confidential, s.available AS available, s.unavailable_reason AS unavailable_reason,
                   paid.name AS paid_domain, paid.reg AS paid_reg
            LIMIT 1
            """,
            {"key": key},
        ).fetchall()
        acct = dict(rows[0]) if rows else None

        decls = [
            dict(r)
            for r in db.execute(
                """
                MATCH (p:Publisher {name: $pub})-[d:DECLARES]->(a:Account {key: $key})
                RETURN d.relationship AS relationship, d.file AS file, d.class AS class, d.pattern AS pattern
                """,
                {"pub": pub_name, "key": key},
            ).fetchall()
        ]

        # Does this account pay the business that runs the previous node's exchange?
        pays_prev: bool | None = None
        if idx > 0 and prev_asi and acct and acct.get("paid_domain"):
            pays_prev = acct.get("paid_reg") == registrable_domain(prev_asi) or bool(
                db.execute(
                    "MATCH (:Domain {name: $paid})-[:RUNS]->(:AdSystem {name: $prev}) RETURN count(*) AS n",
                    {"paid": acct["paid_domain"], "prev": prev_asi},
                ).fetchall()[0]["n"]
            )

        owned = managed = False
        if idx == 0 and acct and acct.get("paid_reg"):
            rel_rows = db.execute(
                """
                MATCH (:Publisher {name: $pub})-[r:OWNED_BY|MANAGED_BY]->(o:Domain) WHERE o.reg = $preg
                RETURN type(r) AS t
                """,
                {"pub": pub_name, "preg": acct["paid_reg"]},
            ).fetchall()
            owned = any(r["t"] == "OWNED_BY" for r in rel_rows)
            managed = any(r["t"] == "MANAGED_BY" for r in rel_rows)

        status = _classify_hop(idx, decls, acct, pub_reg, owned, managed, pays_prev)
        hop_info: dict[str, Any] = {
            "hop": idx,
            "asi": asi,
            "sid": sid,
            "hp": hp,
            "declared_in_ads_txt": bool(decls),
            "declarations": decls,
            "listed": acct.get("listed") if acct else None,
            "seller_type": acct.get("seller_type") if acct else None,
            "seller_name": acct.get("seller_name") if acct else None,
            "paid_domain": acct.get("paid_domain") if acct else None,
            "pays_previous_exchange_operator": pays_prev,
            "status": status,
        }
        for d in decls:
            if d.get("pattern") in citations:
                hop_info["citation"] = citations[d["pattern"]]
        hops_out.append(hop_info)
        prev_asi = asi

    verdict = _overall_verdict(hops_out)
    return {"site": pub_name, "found": True, "verdict": verdict, "hops": hops_out,
            "order": "node 0 = inventory owner's seller account (OpenRTB SupplyChain spec)"}


def _classify_hop(
    idx: int,
    decls: list[dict[str, Any]],
    acct: dict[str, Any] | None,
    pub_reg: str,
    owned: bool,
    managed: bool,
    pays_prev: bool | None,
) -> str:
    if idx == 0 and not decls:
        return "undeclared_by_publisher"
    if not acct or not acct.get("available") or acct.get("listed") is None:
        return "cant_check"
    if acct.get("listed") is False:
        if any(d.get("class") == "known_pattern" for d in decls):
            return "known_pattern"
        return "id_missing"
    if acct.get("confidential") or not acct.get("paid_domain"):
        return "cant_check_confidential"
    if idx == 0:
        direct = [d for d in decls if d["relationship"] == "DIRECT"]
        if direct:
            return direct[0].get("class") or "direct_declared"
        if acct.get("paid_reg") == pub_reg or owned or managed:
            return "reseller_line_paid_to_site"
        return "first_node_paid_to_intermediary"
    if not pays_prev:
        return "disconnected_hop"
    return "linked_declared" if decls else "linked_not_in_ads_txt"


def _overall_verdict(hops: list[dict[str, Any]]) -> str:
    if not hops:
        return "empty_schain"
    statuses = [h["status"] for h in hops]
    bad = {"undeclared_by_publisher", "id_missing", "unexplained", "disconnected_hop"}
    warn = {"vendor_declared_direct"}
    uncertain = {"cant_check", "cant_check_confidential"}
    if any(s in bad for s in statuses):
        return "unverified"
    if any(s in warn for s in statuses):
        return "vendor_declared_direct"
    if "first_node_paid_to_intermediary" in statuses:
        return "incomplete_chain"  # node 0 should be the inventory owner's own account
    if "linked_not_in_ads_txt" in statuses:
        return "reseller_not_in_ads_txt"
    if all(s in uncertain for s in statuses):
        return "cant_check"
    if any(s in uncertain for s in statuses):
        return "partially_verified"
    if any(s == "owner_explained" for s in statuses):
        return "owner_explained"
    if any(s == "manager_explained" for s in statuses):
        return "manager_explained"
    if any(s == "known_pattern" for s in statuses):
        return "known_pattern"
    return "verified"


def top_root_causes(
    db: relate.Connection,
    limit: int = 15,
    include_known_patterns: bool = False,
) -> dict[str, Any]:
    """Roll up non-clean DIRECT lines to controlling paid entities."""
    target_classes = ["vendor_declared_direct", "unexplained"]
    if include_known_patterns:
        target_classes.append("known_pattern")

    tot_row = db.execute(
        """
        MATCH (:Publisher)-[d:DECLARES {relationship: 'DIRECT'}]->(a:Account)-[:PAID_TO]->(:Domain)
        WHERE d.class IN $classes
        RETURN count(*) AS total_lines
        """,
        {"classes": target_classes},
    ).fetchall()
    total_lines = tot_row[0]["total_lines"] if tot_row else 0

    rows = db.execute(
        """
        MATCH (p:Publisher)-[d:DECLARES {relationship: 'DIRECT'}]->(a:Account)-[:PAID_TO]->(e:Domain)
        WHERE d.class IN $classes
        RETURN e.name AS paid_entity, e.reg AS paid_reg,
               count(DISTINCT p) AS publishers, count(*) AS lines,
               count(DISTINCT a.system) AS exchanges,
               collect(DISTINCT d.class) AS classes
        ORDER BY lines DESC
        LIMIT $limit
        """,
        {"classes": target_classes, "limit": limit},
    ).fetchall()

    entities = []
    covered_lines = 0
    for r in rows:
        item = dict(r)
        item["share_pct"] = round(100.0 * item["lines"] / total_lines, 2) if total_lines else 0.0
        covered_lines += item["lines"]
        entities.append(item)

    interm_total_row = db.execute(
        """
        MATCH (:Publisher)-[d:DECLARES {relationship: 'DIRECT'}]->(a:Account)-[:PAID_TO]->(:Domain)
        WHERE d.class = 'vendor_declared_direct' OR d.pattern = 'google_open_bidding'
        RETURN count(*) AS total_lines
        """
    ).fetchall()
    interm_total = interm_total_row[0]["total_lines"] if interm_total_row else 0
    interm_rows = db.execute(
        """
        MATCH (p:Publisher)-[d:DECLARES {relationship: 'DIRECT'}]->(a:Account)-[:PAID_TO]->(e:Domain)
        WHERE d.class = 'vendor_declared_direct' OR d.pattern = 'google_open_bidding'
        RETURN e.name AS paid_entity, count(DISTINCT p) AS publishers, count(*) AS lines
        ORDER BY lines DESC
        LIMIT $limit
        """,
        {"limit": limit},
    ).fetchall()
    interm_covered = sum(r["lines"] for r in interm_rows)

    shared_missing = db.execute(
        """
        MATCH (p:Publisher)-[d:DECLARES {relationship: 'DIRECT', class: 'id_missing'}]->(a:Account)
        WITH a, count(DISTINCT p) AS publishers, count(*) AS lines
        WHERE publishers >= 5
        RETURN a.system AS system, a.seller_id AS seller_id, publishers, lines
        ORDER BY publishers DESC
        LIMIT $limit
        """,
        {"limit": limit},
    ).fetchall()

    return {
        "classes_included": target_classes,
        "total_target_lines": total_lines,
        "top_k": limit,
        "top_k_lines": covered_lines,
        "top_k_coverage_pct": round(100.0 * covered_lines / total_lines, 2) if total_lines else 0.0,
        "intermediary_direct_total": interm_total,
        "intermediary_top_k_lines": interm_covered,
        "intermediary_top_k_coverage_pct": round(100.0 * interm_covered / interm_total, 2) if interm_total else 0.0,
        "entities": entities,
        "shared_missing_accounts": [dict(r) for r in shared_missing],
    }


def _trail_match(depth: int) -> str:
    """MATCH clauses binding `p` (the site) and `src`: a business paid by an exchange for one of the site's
    lines that pays the site (or its declared owner/manager) back through its own exchange, in 1..depth hops.
    Anchored at the site's own domain and walking backwards so the expansion stays small."""
    return f"""
    MATCH (p:Publisher {{name: $site}})-[:DECLARES]->(a0:Account)-[:PAID_TO]->(d0:Domain)
    WHERE a0.seller_type IN ['INTERMEDIARY', 'BOTH'] AND d0.reg <> p.reg
    WITH p, collect(DISTINCT d0.name) AS firsts
    OPTIONAL MATCH (p)-[:OWNED_BY|MANAGED_BY]->(o:Domain)
    WITH p, firsts, [p.reg] + collect(DISTINCT o.reg) AS regs
    MATCH (t:Domain) WHERE t.reg IN regs
    MATCH path = (t)((y:Domain)<-[:PAID_TO]-(a:Account)-[:ON]->(:AdSystem)<-[:RUNS]-(x:Domain)
                 WHERE x.reg <> y.reg){{1,{depth}}}(src:Domain)
    WHERE src.name IN firsts
    """


_CLOSED_TRAILS = """
MATCH (p:Publisher {name: $site})-[:DECLARES]->(a0:Account)-[:PAID_TO]->(d0:Domain)
WHERE a0.seller_type IN ['INTERMEDIARY', 'BOTH'] AND d0.reg <> p.reg
WITH p, collect(DISTINCT d0.name) AS firsts
OPTIONAL MATCH (p)-[:OWNED_BY|MANAGED_BY]->(o:Domain)
WITH p, firsts, [p.reg] + collect(DISTINCT o.reg) AS regs
MATCH (t:Domain) WHERE t.reg IN regs
MATCH (t)<-[:PAID_TO]-(:Account)-[:ON]->(:AdSystem)<-[:RUNS]-(x1:Domain) WHERE x1.reg <> t.reg
WITH firsts, collect(DISTINCT x1) AS hop1
UNWIND hop1 AS x1
OPTIONAL MATCH (x1)<-[:PAID_TO]-(:Account)-[:ON]->(:AdSystem)<-[:RUNS]-(x2:Domain)
WHERE $depth >= 2 AND x2.reg <> x1.reg AND x2.name IN firsts
WITH firsts, hop1, collect(DISTINCT x2.name) AS hop2
RETURN [x IN hop1 WHERE x.name IN firsts | x.name] AS one, hop2 AS two
"""


def closed_trail_businesses(db: relate.Connection, site_name: str, max_depth: int = 2) -> dict[str, int]:
    """{paid business: fewest hops} for every business with a money trail back to the site.

    Same trails as the quantified path pattern in `_trail_match`, but computed as two aggregated hops
    (sets of businesses, not individual paths), so it stays fast on the largest sites where enumerating
    every 2-hop path exceeds Relate's 256 MB expression limit.
    """
    depth = max(1, min(int(max_depth), 2))
    rows = db.execute(_CLOSED_TRAILS, {"site": site_name, "depth": depth}).fetchall()
    if not rows:
        return {}
    out = {n: 2 for n in rows[0]["two"]}
    out.update({n: 1 for n in rows[0]["one"]})
    return out


def resale_chain(db: relate.Connection, site: str, max_depth: int = 2, limit: int = 25) -> dict[str, Any]:
    """Money trails that close back to the site.

    For each business that an exchange pays for one of the site's ads.txt lines, find a route by which
    that business pays the site: it runs its own exchange, an account there is paid to the site (or the
    site's declared owner/manager), possibly through further intermediaries. The trails are routes the
    public records allow, not observed transactions.

    The quantified path pattern starts at the site's own domain and walks backwards, so expansion stays
    small (an unanchored forward walk through large exchanges does not finish).
    """
    pub = _resolve_publisher(db, site)
    if not pub:
        return {"site": norm_domain(site), "found": False, "trails": []}

    depth = max(1, min(int(max_depth), 2))  # depth 3 exceeds Relate's 256 MB expression limit on large sites
    name = pub["name"]
    shown_depth = depth
    q_tail = """
    WITH p, src, path, length(path) / 3 AS hops
    ORDER BY hops, src.name
    LIMIT $limit
    RETURN src.name AS first_paid, hops,
           [n IN reverse(nodes(path)) | coalesce(n.name, n.key)] AS nodes,
           EXISTS { (p)-[:DECLARES]->(fa:Account) WHERE fa = nodes(path)[1] } AS last_account_in_site_ads_txt
    """
    try:
        rows = db.execute(_trail_match(depth) + q_tail, {"site": name, "limit": limit}).fetchall()
    except relate.DataError:
        # The largest sites exceed Relate's 256 MB expression limit when every 2-hop path is enumerated;
        # show 1-hop trails for them (the closed-trail count below still covers 2 hops).
        shown_depth = 1
        rows = db.execute(_trail_match(1) + q_tail, {"site": name, "limit": limit}).fetchall()
    closed = len(closed_trail_businesses(db, name, max_depth=depth))

    trails = []
    for r in rows:
        ns = r["nodes"]  # [paid business, its exchange, account, next business, ..., site/owner]
        steps = [{"business": ns[i], "exchange": ns[i + 1], "account": ns[i + 2], "pays": ns[i + 3]}
                 for i in range(0, len(ns) - 1, 3)]
        trails.append({
            "first_paid": r["first_paid"],
            "hops": r["hops"],
            "steps": steps,
            "last_account_in_site_ads_txt": r["last_account_in_site_ads_txt"],
            "evidence": [f"{s['business']} -RUNS-> {s['exchange']}; account {s['account']} -PAID_TO-> {s['pays']}"
                         for s in steps],
        })

    summary = db.execute(
        """
        MATCH (p:Publisher {name: $site})-[:DECLARES]->(a0:Account)-[:PAID_TO]->(d0:Domain)
        WHERE a0.seller_type IN ['INTERMEDIARY', 'BOTH'] AND d0.reg <> p.reg
        RETURN count(DISTINCT d0) AS paid_intermediaries,
               count(DISTINCT CASE WHEN EXISTS { (d0)-[:RUNS]->(:AdSystem) } THEN d0 END) AS run_an_exchange
        """,
        {"site": name},
    ).fetchall()[0]
    return {
        "site": name,
        "found": True,
        "max_depth": depth,
        "trails_shown_max_hops": shown_depth,
        "paid_intermediaries": summary["paid_intermediaries"],
        "paid_intermediaries_running_an_exchange": summary["run_an_exchange"],
        "paid_intermediaries_with_closed_trail": closed,
        "trails_returned": len(trails),
        "note": "Routes allowed by the public records on the snapshot date, not observed transactions.",
        "trails": trails,
    }


def reverse_claims(db: relate.Connection, site: str, limit: int = 50) -> dict[str, Any]:
    """Find PUBLISHER/BOTH accounts in sellers.json paid to `site` that `site` does not declare.

    Some exchanges serve one sellers.json under two names (e.g. xandr.com and appnexus.com). An account counts as
    declared when the site declares the same seller ID, paid to the same domain, on a system whose sellers.json
    has the same seller count (in the snapshot, these twins serve byte-identical files).
    """
    pub = _resolve_publisher(db, site)
    reg = pub["reg"] if pub else registrable_domain(norm_domain(site))
    name = pub["name"] if pub else norm_domain(site)

    rows = db.execute(
        """
        MATCH (s:AdSystem)<-[:ON]-(a:Account)-[:PAID_TO]->(d:Domain {reg: $reg})
        WHERE a.listed = true AND NOT coalesce(a.confidential, false)
          AND a.seller_type IN ['PUBLISHER', 'BOTH']
          AND NOT EXISTS { (:Publisher {reg: $reg})-[:DECLARES]->(a) }
          AND NOT EXISTS { (:Publisher {reg: $reg})-[:DECLARES]->(a2:Account {seller_id: a.seller_id})-[:PAID_TO]->(d),
                                 (a2)-[:ON]->(s2:AdSystem) WHERE s2.sellers_total = s.sellers_total }
        RETURN a.system AS system, a.seller_id AS seller_id, a.seller_type AS seller_type,
               d.name AS paid_domain
        ORDER BY system, seller_id
        LIMIT $limit
        """,
        {"reg": reg, "limit": limit},
    ).fetchall()

    claims = [
        {
            **dict(r),
            "note": f"Listed in {r['system']} sellers.json as {r['seller_type']} paid to {r['paid_domain']}; not declared in {name} ads.txt/app-ads.txt.",
        }
        for r in rows
    ]
    cnt_row = db.execute(
        """
        MATCH (s:AdSystem)<-[:ON]-(a:Account)-[:PAID_TO]->(d:Domain {reg: $reg})
        WHERE a.listed = true AND NOT coalesce(a.confidential, false)
          AND a.seller_type IN ['PUBLISHER', 'BOTH']
          AND NOT EXISTS { (:Publisher {reg: $reg})-[:DECLARES]->(a) }
          AND NOT EXISTS { (:Publisher {reg: $reg})-[:DECLARES]->(a2:Account {seller_id: a.seller_id})-[:PAID_TO]->(d),
                                 (a2)-[:ON]->(s2:AdSystem) WHERE s2.sellers_total = s.sellers_total }
        RETURN count(*) AS n
        """,
        {"reg": reg},
    ).fetchall()
    return {
        "site": name,
        "reg": reg,
        "total_found": cnt_row[0]["n"] if cnt_row else len(claims),
        "claims": claims,
    }


def graph_stats(db: relate.Connection) -> dict[str, Any]:
    """Compute overall snapshot, system coverage, and DIRECT classification metrics."""
    node_counts = {
        "publishers": db.execute("MATCH (p:Publisher) RETURN count(p) AS n").fetchall()[0]["n"],
        "domains": db.execute("MATCH (d:Domain) RETURN count(d) AS n").fetchall()[0]["n"],
        "ad_systems": db.execute("MATCH (s:AdSystem) RETURN count(s) AS n").fetchall()[0]["n"],
        "accounts": db.execute("MATCH (a:Account) RETURN count(a) AS n").fetchall()[0]["n"],
    }
    sys_avail = db.execute(
        "MATCH (s:AdSystem) WHERE s.sellers_total IS NOT NULL OR s.unavailable_reason IS NOT NULL "
        "RETURN s.available AS available, count(*) AS n"
    ).fetchall()
    decl_rels = {
        r["rel"]: r["n"]
        for r in db.execute(
            "MATCH ()-[d:DECLARES]->() RETURN d.relationship AS rel, count(*) AS n"
        ).fetchall()
    }
    class_rows = db.execute(
        """
        MATCH ()-[d:DECLARES {relationship: 'DIRECT'}]->()
        RETURN coalesce(d.class, 'unclassified') AS class, d.pattern AS pattern, count(*) AS n
        ORDER BY n DESC
        """
    ).fetchall()

    direct_total = decl_rels.get("DIRECT", 0)
    by_class: dict[str, int] = {c: 0 for c in CLASS_NAMES}
    by_pattern: dict[str, int] = {}
    for r in class_rows:
        cls = r["class"]
        n = r["n"]
        by_class[cls] = by_class.get(cls, 0) + n
        if r["pattern"]:
            by_pattern[r["pattern"]] = by_pattern.get(r["pattern"], 0) + n

    checkable = direct_total - by_class.get("cant_check", 0)
    resolved_paid = (
        by_class.get("clean", 0)
        + by_class.get("owner_explained", 0)
        + by_class.get("manager_explained", 0)
        + by_pattern.get("google_open_bidding", 0)
        + by_class.get("vendor_declared_direct", 0)
        + by_class.get("unexplained", 0)
    )
    paid_mismatches = resolved_paid - by_class.get("clean", 0)
    naive_mismatches = checkable - by_class.get("clean", 0)
    explained_by_rel = by_class.get("owner_explained", 0) + by_class.get("manager_explained", 0)

    return {
        "nodes": node_counts,
        "systems_probed": {str(r["available"]): r["n"] for r in sys_avail},
        "declarations": decl_rels,
        "direct_total": direct_total,
        "direct_checkable": checkable,
        "direct_resolved_paid": resolved_paid,
        "direct_by_class": by_class,
        "direct_by_pattern": by_pattern,
        "ownership_manager_explained_pct_of_paid_mismatches": (
            round(100.0 * explained_by_rel / paid_mismatches, 2) if paid_mismatches else 0.0
        ),
        "ownership_manager_explained_pct_of_naive_mismatches": (
            round(100.0 * explained_by_rel / naive_mismatches, 2) if naive_mismatches else 0.0
        ),
        "id_missing_pct_of_checkable": (
            round(100.0 * by_class.get("id_missing", 0) / checkable, 2) if checkable else 0.0
        ),
        # Google alone is ~80% missing; report the rest separately so the rate is comparable to published studies.
        "id_missing_pct_of_checkable_excl_google": _missing_excl(db, by_class.get("id_missing", 0), checkable, "google.com"),
    }


def _missing_excl(db: relate.Connection, missing: int, checkable: int, system: str) -> float:
    row = db.execute(
        """
        MATCH (:Publisher)-[d:DECLARES {relationship: 'DIRECT'}]->(a:Account {system: $sys})
        WHERE d.class <> 'cant_check'
        RETURN count(*) AS checkable, sum(CASE WHEN d.class = 'id_missing' THEN 1 ELSE 0 END) AS missing
        """,
        {"sys": system},
    ).fetchall()[0]
    rest_checkable = checkable - row["checkable"]
    return round(100.0 * (missing - row["missing"]) / rest_checkable, 2) if rest_checkable else 0.0
