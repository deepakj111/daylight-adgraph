"""Classify DIRECT ads.txt declarations using graph ownership, management, and known patterns."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

DEFAULT_RULES_PATH = Path(__file__).resolve().parents[2] / "rules" / "known_patterns.yaml"

CLASS_NAMES = (
    "clean",
    "owner_explained",
    "manager_explained",
    "known_pattern",
    "vendor_declared_direct",
    "id_missing",
    "unexplained",
    "cant_check",
)


def citation_urls(rules: dict[str, Any]) -> dict[str, str]:
    """pattern id -> first citation URL (rules may give `citations: [{url, quote}]` or a single `citation`)."""
    out = {}
    for p in rules.get("patterns", []):
        if "id" not in p:
            continue
        cites = p.get("citations") or []
        out[p["id"]] = cites[0].get("url", "") if cites else p.get("citation", "")
    return out


def load_rules(path: str | Path | None = None) -> dict[str, Any]:
    p = Path(path) if path else DEFAULT_RULES_PATH
    with p.open("r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    return data


def _patterns_by_id(rules: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {p["id"]: p for p in rules.get("patterns", []) if "id" in p}


def build_classification_cypher(rules: dict[str, Any], batched: bool = False) -> str:
    """Build a deterministic Cypher statement that classifies DIRECT DECLARES edges."""
    by_id = _patterns_by_id(rules)
    ob = by_id.get("google_open_bidding", {})
    ob_match = ob.get("match", {})
    ob_paid = ob_match.get("paid_domain", "google.com")
    ob_names = ob_match.get("seller_name_substrings", ["OB", "EB", "Google"])
    ob_suffixes = ob_match.get("seller_id_suffixes", ["-eb", "-OB"])

    unlisted = by_id.get("google_not_listed", {})
    unlisted_match = unlisted.get("match", {})
    unlisted_sys = unlisted_match.get("system", "google.com")
    unlisted_prefix = unlisted_match.get("seller_id_prefix", "pub-")

    # Build safe literal conditions from rulebook parameters.
    ob_name_conds = " OR ".join(
        f"coalesce(a.seller_name, '') CONTAINS '{s}'" for s in ob_names
    )
    ob_suffix_conds = " OR ".join(
        f"a.seller_id ENDS WITH '{s}'" for s in ob_suffixes
    )
    ob_cond = (
        f"(paid IS NOT NULL AND paid.name = '{ob_paid}' "
        f"AND a.seller_type IN ['INTERMEDIARY', 'BOTH'] "
        f"AND ({ob_name_conds} OR {ob_suffix_conds}))"
    )
    unlisted_cond = (
        f"(s.name = '{unlisted_sys}' AND a.listed = false "
        f"AND a.seller_id STARTS WITH '{unlisted_prefix}')"
    )
    pub_filter = "WHERE p.name IN $pubs" if batched else ""

    return f"""
MATCH (p:Publisher)
{pub_filter}
OPTIONAL MATCH (p)-[:OWNED_BY]->(o:Domain)
WITH p, collect(DISTINCT o.reg) AS owner_regs
OPTIONAL MATCH (p)-[:MANAGED_BY]->(m:Domain)
WITH p, owner_regs, collect(DISTINCT m.reg) AS mgr_regs
MATCH (p)-[d:DECLARES {{relationship: 'DIRECT'}}]->(a:Account)-[:ON]->(s:AdSystem)
OPTIONAL MATCH (a)-[:PAID_TO]->(paid:Domain)
WITH p, d, a, s, paid,
     (paid IS NOT NULL AND paid.reg IN owner_regs) AS by_owner,
     (paid IS NOT NULL AND paid.reg IN mgr_regs) AS by_manager
WITH p, d, a, s, paid, by_owner, by_manager,
     CASE
       WHEN NOT coalesce(s.available, false) OR a.listed IS NULL THEN 'cant_check'
       WHEN a.listed = false THEN 'id_missing'
       WHEN coalesce(a.confidential, false) THEN 'cant_check'
       WHEN paid IS NULL THEN 'cant_check'
       WHEN paid.reg = p.reg THEN 'clean'
       WHEN by_owner THEN 'owner_explained'
       WHEN by_manager THEN 'manager_explained'
       WHEN a.seller_type IN ['INTERMEDIARY', 'BOTH'] AND {ob_cond} THEN 'known_pattern'
       WHEN a.seller_type IN ['INTERMEDIARY', 'BOTH'] THEN 'vendor_declared_direct'
       ELSE 'unexplained'
     END AS cls,
     CASE
       WHEN coalesce(s.available, false) AND a.listed = false AND {unlisted_cond}
         THEN 'google_not_listed'
       WHEN coalesce(s.available, false) AND a.listed = true AND NOT coalesce(a.confidential, false)
            AND paid IS NOT NULL AND paid.reg <> p.reg AND NOT by_owner AND NOT by_manager
            AND a.seller_type IN ['INTERMEDIARY', 'BOTH'] AND {ob_cond}
         THEN 'google_open_bidding'
       ELSE NULL
     END AS pat
SET d.class = cls, d.pattern = pat
RETURN count(*) AS n
""".strip()


def enrich_graph(
    db: Any,
    rules_path: str | Path | None = None,
    batch_size: int = 150,
) -> list[dict[str, Any]]:
    """Run batched Cypher classification enrichment on a writable Relate connection."""
    rules = load_rules(rules_path)
    cypher = build_classification_cypher(rules, batched=True)
    pub_names = [
        r["name"]
        for r in db.execute("MATCH (p:Publisher) RETURN p.name AS name ORDER BY p.name").fetchall()
    ]
    for i in range(0, len(pub_names), batch_size):
        batch = pub_names[i : i + batch_size]
        db.execute(cypher, {"pubs": batch}).fetchall()
        db.commit()

    rows = db.execute(
        """
        MATCH ()-[d:DECLARES {relationship: 'DIRECT'}]->()
        RETURN coalesce(d.class, 'unclassified') AS class, d.pattern AS pattern, count(*) AS n
        ORDER BY n DESC
        """
    ).fetchall()
    return [dict(r) for r in rows]
