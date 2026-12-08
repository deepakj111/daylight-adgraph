from daylight.adstxt import norm_domain, parse, looks_like_html
from daylight.sellers import normalise_seller


def test_parse_records_variables_and_privacy():
    txt = "﻿# comment\nOWNERDOMAIN=Example.com\nMANAGERDOMAIN=mgr.com,US\nCONTACT=someone@example.com\n" \
          "google.com, pub-123, DIRECT, f08c47fec0942fa0 # inline\n" \
          "AppNexus.com, 42, reseller;ext=1\n" \
          "bad line\n" \
          "pubmatic.com, 7, PARTNER\n"
    a = parse(txt)
    assert [(r.ad_system, r.seller_id, r.relationship) for r in a.records] == [
        ("google.com", "pub-123", "DIRECT"), ("appnexus.com", "42", "RESELLER")]
    assert a.records[0].cert_id == "f08c47fec0942fa0"
    assert a.owners() == ["example.com"]
    assert a.managers() == [{"domain": "mgr.com", "country": "US"}]
    assert "CONTACT" not in a.variables  # personal data is never kept
    assert a.invalid_lines == 2


def test_norm_domain_and_html():
    assert norm_domain("https://WWW.Example.com/path") == "example.com"
    assert looks_like_html("<!DOCTYPE html><html>")
    assert not looks_like_html("google.com, 1, DIRECT")


def test_sellers_normalisation_drops_individual_names():
    pub = normalise_seller("x.com", {"seller_id": 5, "seller_type": "PUBLISHER", "name": "Jane Doe", "domain": "jane.blog"})
    assert "name" not in pub and pub["seller_id"] == "5" and pub["domain"] == "jane.blog"
    mid = normalise_seller("x.com", {"seller_id": "a", "seller_type": "intermediary", "name": "Acme Media"})
    assert mid["name"] == "Acme Media" and mid["seller_type"] == "INTERMEDIARY"
    assert normalise_seller("x.com", {"seller_type": "BOTH"}) is None


def test_emails_are_scrubbed_everywhere():
    from daylight.adstxt import norm_domain, parse, scrub_emails
    from daylight.sellers import normalise_seller

    assert scrub_emails("net/jane.doe@corp.eu") == "net/[redacted]@corp.eu"
    assert scrub_emails("12345") == "12345"
    assert norm_domain("Jane@Corp.com") == "corp.com"
    rec = parse("ex.com, net/jane.doe@corp.eu, DIRECT\n").records[0]
    assert rec.seller_id == "net/[redacted]@corp.eu"
    s = normalise_seller("ex.com", {"seller_id": "net/jane.doe@corp.eu", "seller_type": "INTERMEDIARY",
                                    "name": "jane@gmail.com (via X)", "domain": "jane@corp.eu"})
    assert s["seller_id"] == rec.seller_id  # still matches the ads.txt side
    assert "jane" not in s["name"] and s["domain"] == "corp.eu"
