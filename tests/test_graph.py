"""Golden graph tests: PSL, redirect validation, classification classes, and Cypher queries."""
from __future__ import annotations

import gzip
import json
import os
import shutil
from pathlib import Path

import pytest

from daylight.build import build
from daylight.domains import registrable_domain
from daylight.queries import (
    explain_domain,
    graph_stats,
    open_db,
    resale_chain,
    reverse_claims,
    top_root_causes,
    verify_path,
)
from daylight.sellers import validate_sellers_url


def _write_gz(path: Path, rows: list[dict]) -> None:
    with gzip.open(path, "wt", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")


def test_registrable_domain_psl():
    assert registrable_domain("sport.news-a.co.uk") == "news-a.co.uk"
    assert registrable_domain("news-a.co.uk") == "news-a.co.uk"
    assert registrable_domain("www.bbc.co.uk") == "bbc.co.uk"
    assert registrable_domain("cnn.com") == "cnn.com"
    assert registrable_domain("www.ck") == "www.ck"
    assert registrable_domain("foo.bar.ck") == "foo.bar.ck"


def test_validate_sellers_url():
    assert validate_sellers_url("pubmatic.com", "https://cdn.pubmatic.com/sellers.json") == (True, "")
    assert validate_sellers_url("appnexus.com", "https://acdn.adnxs.com/sellers/1d/appnexus/sellers.json") == (True, "")
    assert validate_sellers_url("sovrn.com", "https://lijit.com/sellers.json") == (True, "")
    ok_c, reason_c = validate_sellers_url("criteo.com", "https://themediagrid.com/sellers.json")
    assert not ok_c and "themediagrid.com" in reason_c
    ok_e, reason_e = validate_sellers_url("emxdgt.com", "https://ssp.cadent.com/sellers.json")
    assert not ok_e and "ssp.cadent.com" in reason_e


def test_golden_graph_all_classes_and_queries(tmp_path: Path):
    relate_bin = shutil.which("relate") or str(Path.home() / ".local" / "bin" / "relate")
    if not os.path.exists(relate_bin):
        pytest.skip("relate binary not installed")

    snap = tmp_path / "snap"
    snap.mkdir()
    pubs = [
        {
            "domain": "sport.news-a.co.uk",
            "rank": 42,
            "owners": ["mediagroup.com"],
            "managers": [{"domain": "salesco.com", "country": "GB"}],
            "files": [{"kind": "ads", "final_url": "https://sport.news-a.co.uk/ads.txt", "records": 12, "invalid_lines": 0}],
        }
    ]
    decls = [
        # 1. clean (PSL co.uk match: sport.news-a.co.uk -> news-a.co.uk)
        {"domain": "sport.news-a.co.uk", "file": "ads", "system": "ex1.com", "seller_id": "100", "relationship": "DIRECT", "cert_id": ""},
        # 2. owner_explained (OWNERDOMAIN=mediagroup.com, paid=sub.mediagroup.com)
        {"domain": "sport.news-a.co.uk", "file": "ads", "system": "ex1.com", "seller_id": "101", "relationship": "DIRECT", "cert_id": ""},
        # 3. manager_explained (MANAGERDOMAIN=salesco.com)
        {"domain": "sport.news-a.co.uk", "file": "ads", "system": "ex1.com", "seller_id": "102", "relationship": "DIRECT", "cert_id": ""},
        # 4. known_pattern: google_open_bidding
        {"domain": "sport.news-a.co.uk", "file": "ads", "system": "ex1.com", "seller_id": "103", "relationship": "DIRECT", "cert_id": ""},
        # 5. id_missing, annotated google_not_listed (class unchanged: no documented rule explains it)
        {"domain": "sport.news-a.co.uk", "file": "ads", "system": "google.com", "seller_id": "pub-9999999999999999", "relationship": "DIRECT", "cert_id": ""},
        # 6. vendor_declared_direct
        {"domain": "sport.news-a.co.uk", "file": "ads", "system": "ex1.com", "seller_id": "104", "relationship": "DIRECT", "cert_id": ""},
        # 7. id_missing
        {"domain": "sport.news-a.co.uk", "file": "ads", "system": "ex1.com", "seller_id": "999", "relationship": "DIRECT", "cert_id": ""},
        # 8. unexplained (PUBLISHER account paid to unrelated.org)
        {"domain": "sport.news-a.co.uk", "file": "ads", "system": "ex1.com", "seller_id": "105", "relationship": "DIRECT", "cert_id": ""},
        # 9. cant_check (unavailable system)
        {"domain": "sport.news-a.co.uk", "file": "ads", "system": "down-ex.com", "seller_id": "200", "relationship": "DIRECT", "cert_id": ""},
        # 10. cant_check (redirected cross-domain sellers.json rejected at build time)
        {"domain": "sport.news-a.co.uk", "file": "ads", "system": "criteo.com", "seller_id": "300", "relationship": "DIRECT", "cert_id": ""},
        # 11. cant_check (confidential seller)
        {"domain": "sport.news-a.co.uk", "file": "ads", "system": "ex1.com", "seller_id": "106", "relationship": "DIRECT", "cert_id": ""},
        # 12. RESELLER declaration (excluded from DIRECT class counts, used in verify_path)
        {"domain": "sport.news-a.co.uk", "file": "ads", "system": "ex1.com", "seller_id": "108", "relationship": "RESELLER", "cert_id": ""},
        # clean: the site's own account on vendor-x.com's exchange (closes the money trail ex1 -> vendor-x -> site)
        {"domain": "sport.news-a.co.uk", "file": "ads", "system": "vendor-x.com", "seller_id": "56", "relationship": "DIRECT", "cert_id": ""},
    ]
    sellers = [
        {"system": "ex1.com", "seller_id": "100", "seller_type": "PUBLISHER", "domain": "news-a.co.uk", "is_confidential": False, "is_passthrough": False},
        {"system": "ex1.com", "seller_id": "101", "seller_type": "PUBLISHER", "domain": "sub.mediagroup.com", "is_confidential": False, "is_passthrough": False},
        {"system": "ex1.com", "seller_id": "102", "seller_type": "BOTH", "domain": "salesco.com", "is_confidential": False, "is_passthrough": False, "name": "SalesCo"},
        {"system": "ex1.com", "seller_id": "103", "seller_type": "INTERMEDIARY", "domain": "google.com", "is_confidential": False, "is_passthrough": False, "name": "Google LLC (via EB)"},
        {"system": "ex1.com", "seller_id": "104", "seller_type": "INTERMEDIARY", "domain": "vendor-x.com", "is_confidential": False, "is_passthrough": False, "name": "Vendor X"},
        {"system": "ex1.com", "seller_id": "105", "seller_type": "PUBLISHER", "domain": "unrelated.org", "is_confidential": False, "is_passthrough": False},
        {"system": "ex1.com", "seller_id": "106", "seller_type": "PUBLISHER", "domain": "", "is_confidential": True, "is_passthrough": False},
        # Reverse claim: PUBLISHER paid to news-a.co.uk not declared by sport.news-a.co.uk
        {"system": "ex1.com", "seller_id": "107", "seller_type": "PUBLISHER", "domain": "news-a.co.uk", "is_confidential": False, "is_passthrough": False},
        {"system": "ex1.com", "seller_id": "108", "seller_type": "INTERMEDIARY", "domain": "vendor-x.com", "is_confidential": False, "is_passthrough": False, "name": "Vendor X"},
        # 2nd-hop account on vendor-x.com for resale chain
        {"system": "vendor-x.com", "seller_id": "55", "seller_type": "INTERMEDIARY", "domain": "reseller-z.com", "is_confidential": False, "is_passthrough": False, "name": "Reseller Z"},
        {"system": "vendor-x.com", "seller_id": "56", "seller_type": "PUBLISHER", "domain": "news-a.co.uk", "is_confidential": False, "is_passthrough": False},
        # Bogus redirected entry on criteo.com that build() must ignore
        {"system": "criteo.com", "seller_id": "300", "seller_type": "PUBLISHER", "domain": "unrelated.org", "is_confidential": False, "is_passthrough": False},
    ]
    systems = [
        {"system": "ex1.com", "available": True, "references": 9, "final_url": "https://ex1.com/sellers.json", "sellers_total": 9},
        {"system": "google.com", "available": True, "references": 1, "final_url": "https://storage.googleapis.com/adx-rtb-dictionaries/sellers.json", "sellers_total": 10},
        {"system": "vendor-x.com", "available": True, "references": 1, "final_url": "https://vendor-x.com/sellers.json", "sellers_total": 2},
        {"system": "down-ex.com", "available": False, "references": 1, "unavailable_reason": "HTTPError:404"},
        {"system": "criteo.com", "available": True, "references": 1, "final_url": "https://themediagrid.com/sellers.json", "sellers_total": 1},
    ]
    _write_gz(snap / "publishers.jsonl.gz", pubs)
    _write_gz(snap / "declarations.jsonl.gz", decls)
    _write_gz(snap / "sellers.jsonl.gz", sellers)
    _write_gz(snap / "systems.jsonl.gz", systems)
    (snap / "manifest.json").write_text(json.dumps({"snapshot_date": "2026-12-08"}))

    db_path = tmp_path / "golden.rl"
    build(str(snap), str(db_path), str(tmp_path / "work"), relate_bin=relate_bin)

    db = open_db(db_path)
    try:
        ex = explain_domain(db, "sport.news-a.co.uk", include_clean=True)
        assert ex["found"] is True
        assert ex["counts"] == {
            "clean": 2,
            "owner_explained": 1,
            "manager_explained": 1,
            "known_pattern": 1,
            "vendor_declared_direct": 1,
            "id_missing": 2,
            "unexplained": 1,
            "cant_check": 3,
        }
        assert ex["direct_total"] == 12
        assert ex["reseller_total"] == 1
        by_sid = {(l["system"], l["seller_id"]): l for l in ex["lines"]}
        assert by_sid[("ex1.com", "103")]["pattern"] == "google_open_bidding"
        assert by_sid[("google.com", "pub-9999999999999999")]["pattern"] == "google_not_listed"
        assert by_sid[("google.com", "pub-9999999999999999")]["class"] == "id_missing"
        assert by_sid[("criteo.com", "300")]["class"] == "cant_check"

        # Reverse claims
        rev = reverse_claims(db, "sport.news-a.co.uk")
        assert rev["total_found"] == 1
        assert rev["claims"][0]["seller_id"] == "107"

        # Money trail: ex1.com pays vendor-x.com (lines 104/108); vendor-x.com's exchange pays the site via account 56
        tr = resale_chain(db, "sport.news-a.co.uk", max_depth=2)
        assert tr["paid_intermediaries_with_closed_trail"] == 1
        one_hop = [t for t in tr["trails"] if t["hops"] == 1]
        assert one_hop and one_hop[0]["first_paid"] == "vendor-x.com"
        assert one_hop[0]["steps"][0]["account"] == "vendor-x.com|56"
        assert one_hop[0]["steps"][0]["pays"] == "news-a.co.uk"
        assert one_hop[0]["last_account_in_site_ads_txt"] is True
        assert not any(s["pays"] == "reseller-z.com" for t in tr["trails"] for s in t["steps"])

        # Root causes
        rc = top_root_causes(db, limit=10)
        assert rc["total_target_lines"] == 2  # vendor-x.com (1) + unrelated.org (1)
        assert rc["top_k_coverage_pct"] == 100.0
        paid_names = {e["paid_entity"] for e in rc["entities"]}
        assert paid_names == {"vendor-x.com", "unrelated.org"}

        # verify_path
        vp_ok = verify_path(db, "sport.news-a.co.uk", [{"asi": "ex1.com", "sid": "101", "hp": 1}])
        assert vp_ok["verdict"] == "owner_explained"

        # Spec order: node 0 = the site's own seller account; node 1 = ex1.com paying vendor-x.com (runs node 0's exchange)
        vp_chain = verify_path(
            db,
            "sport.news-a.co.uk",
            [{"asi": "vendor-x.com", "sid": "56", "hp": 1}, {"asi": "ex1.com", "sid": "108", "hp": 1}],
        )
        assert [h["status"] for h in vp_chain["hops"]] == ["clean", "linked_declared"]
        assert vp_chain["hops"][1]["pays_previous_exchange_operator"] is True
        assert vp_chain["verdict"] == "verified"

        # Reversed order breaks the links
        vp_rev = verify_path(
            db,
            "sport.news-a.co.uk",
            [{"asi": "ex1.com", "sid": "108", "hp": 1}, {"asi": "vendor-x.com", "sid": "55", "hp": 1}],
        )
        assert [h["status"] for h in vp_rev["hops"]] == ["first_node_paid_to_intermediary", "disconnected_hop"]
        assert vp_rev["verdict"] == "unverified"

        vp_bad = verify_path(db, "sport.news-a.co.uk", [{"asi": "ex1.com", "sid": "does-not-exist", "hp": 1}])
        assert vp_bad["verdict"] == "unverified"

        st = graph_stats(db)
        assert st["direct_total"] == 12
        assert st["direct_checkable"] == 9
        assert st["direct_by_class"]["id_missing"] == 2
        # 2 missing of 9 checkable overall; excluding google.com's 1 missing line: 1 of 8
        assert st["id_missing_pct_of_checkable"] == round(200 / 9, 2)
        assert st["id_missing_pct_of_checkable_excl_google"] == 12.5
    finally:
        db.close()
