import json

from daylight.anonymise import Anonymiser


def test_anonymiser_hides_intermediaries_but_keeps_site_owner_and_google():
    report = {
        "site": "news-a.co.uk",
        "owners": ["mediagroup.com"],
        "managers": [],
        "lines": [
            {"system": "pubmatic.com", "seller_id": "157235", "seller_name": "Vendor X LLC", "paid_domain": "vendor-x.com",
             "cert_id": "5d62403b186f2ace",
             "evidence": ["news-a.co.uk -DECLARES(DIRECT, ads)-> pubmatic.com|157235",
                          "pubmatic.com|157235 -PAID_TO-> vendor-x.com (seller_type=INTERMEDIARY)"]},
            {"system": "ex1.com", "seller_id": "1", "paid_domain": "sub.mediagroup.com",
             "evidence": ["ex1.com|1 -PAID_TO-> sub.mediagroup.com", "news-a.co.uk -OWNED_BY-> mediagroup.com"]},
            {"system": "google.com", "seller_id": "pub-123", "paid_domain": None,
             "evidence": ["google.com|pub-123 not found in google.com sellers.json"]},
        ],
    }
    trails = {"site": "news-a.co.uk", "trails": [
        {"first_paid": "vendor-x.com", "steps": [{"business": "vendor-x.com", "exchange": "vendor-x.com",
                                                  "account": "vendor-x.com|10", "pays": "news-a.co.uk"}],
         "evidence": ["vendor-x.com -RUNS-> vendor-x.com; account vendor-x.com|10 -PAID_TO-> news-a.co.uk"]}]}

    rep, tr = Anonymiser().apply(report, trails)
    dump = json.dumps([rep, tr])

    for secret in ("pubmatic", "vendor-x", "Vendor X", "157235", "ex1.com", "5d62403b186f2ace", "pub-123", "|10"):
        assert secret not in dump, secret
    assert "news-a.co.uk" in dump and "mediagroup.com" in dump and "google.com" in dump
    assert rep["lines"][0]["paid_domain"] == tr["trails"][0]["first_paid"]  # same company, same alias
    assert rep["lines"][0]["seller_name"] == "[hidden]"
    assert rep["lines"][0]["evidence"][1].startswith(rep["lines"][0]["system"] + "|id-")
    # "|1" must not clip other IDs such as "|10": the trail's evidence names exactly its own account alias
    acct = tr["trails"][0]["steps"][0]["account"]
    assert acct != rep["lines"][1]["system"] + "|" + rep["lines"][1]["seller_id"]
    assert f"account {acct} -PAID_TO->" in tr["trails"][0]["evidence"][0]


def test_anonymiser_keeps_managers_given_as_dicts():
    # explain_domain returns managers as {"domain", "country"} dicts (a site may list one per country).
    report = {
        "site": "news-b.com",
        "owners": [],
        "managers": [{"domain": "salesco.com", "country": "US"}, {"domain": "salesco.com", "country": "GB"}],
        "lines": [{"system": "ex2.com", "seller_id": "9", "paid_domain": "salesco.com", "manager_domain": "salesco.com",
                   "evidence": ["news-b.com -MANAGED_BY-> salesco.com"]},
                  {"system": "ex2.com", "seller_id": "10", "paid_domain": "other-reseller.com",
                   "evidence": ["ex2.com|10 -PAID_TO-> other-reseller.com"]}],
    }
    (rep,) = Anonymiser().apply(report)
    dump = json.dumps(rep)
    assert "salesco.com" in dump and rep["lines"][0]["manager_domain"] == "salesco.com"
    assert "other-reseller" not in dump and "ex2.com" not in dump
