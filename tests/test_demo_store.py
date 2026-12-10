"""The committed demo store opens without the relate CLI and gives the same per-site answers as the full store."""
from pathlib import Path

import pytest

from daylight.queries import explain_domain, graph_stats, open_db, resale_chain, verify_path

DEMO = Path(__file__).resolve().parent.parent / "data" / "daylight-demo.rl"
CNN_SCHAIN = [{"asi": "152media.info", "sid": "152M644", "hp": 1}, {"asi": "teads.tv", "sid": "21627", "hp": 1}]


@pytest.fixture(scope="module")
def db():
    if not DEMO.exists():
        pytest.skip("demo store not built")
    conn = open_db(str(DEMO))
    yield conn
    conn.close()


def test_demo_covers_every_class(db):
    s = graph_stats(db)
    assert s["nodes"]["publishers"] == 73
    classes = {c for c, n in s["direct_by_class"].items() if n}
    assert {"clean", "owner_explained", "manager_explained", "known_pattern", "vendor_declared_direct",
            "id_missing", "unexplained", "cant_check"} <= classes


def test_bbc_matches_full_store(db):
    e = explain_domain(db, site="bbc.co.uk", limit=1)
    assert e["direct_total"] == 83
    assert e["counts"]["owner_explained"] == 35
    assert e["counts"]["clean"] == 0


def test_cnn_schain_and_trails(db):
    assert verify_path(db, site="cnn.com", schain=CNN_SCHAIN)["verdict"] == "verified"
    assert verify_path(db, site="cnn.com", schain=CNN_SCHAIN[::-1])["verdict"] == "unverified"
    r = resale_chain(db, site="cnn.com", max_depth=2, limit=3)
    assert r["paid_intermediaries"] == 123
    assert r["paid_intermediaries_with_closed_trail"] == 31


def test_explain_lists_each_line_once_and_anonymises_manager_sites(db):
    from daylight.anonymise import Anonymiser
    # futbin.com repeats MANAGERDOMAIN once per country; each DIRECT line must still appear once.
    e = explain_domain(db, site="futbin.com", limit=1000, include_clean=True)
    assert e["direct_total"] == 125 and len(e["lines"]) == 125 == sum(e["counts"].values())
    # cnn.com declares a manager; anonymising its report must not crash and must keep the site's own name.
    c = explain_domain(db, site="cnn.com", limit=50)
    (anon,) = Anonymiser().apply(c)
    assert anon["site"] == "cnn.com" and "pubmatic" not in str(anon)
