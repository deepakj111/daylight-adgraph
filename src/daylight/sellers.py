"""sellers.json handling (IAB Tech Lab sellers.json 1.0).

Seller IDs are namespaced by the ad system whose sellers.json lists them, so ad-system domains
are never merged by company name (e.g. tremorhub.com and rubiconproject.com belong to the same
company but publish different seller-ID spaces). Two ad-system domains are treated as one file
only when their sellers.json bytes are identical (detected at crawl time).

Privacy: a PUBLISHER-type seller can be a private individual, so seller names are kept only
for INTERMEDIARY / BOTH sellers (businesses that resell inventory). Contact fields are never kept.
"""
from __future__ import annotations

from urllib.parse import urlparse

from .adstxt import norm_domain, scrub_emails
from .domains import registrable_domain

SELLER_TYPES = {"PUBLISHER", "INTERMEDIARY", "BOTH"}

# Exchanges whose sellers.json is documented at an alternative operational domain/URL.
SELLERS_URLS = {
    "google.com": [
        "https://storage.googleapis.com/adx-rtb-dictionaries/sellers.json",
        "https://realtimebidding.google.com/sellers.json",
    ],
    # Sovrn's exchange runs on lijit.com; 87% of sovrn.com IDs declared in ads.txt are listed there (2026-12-08).
    "sovrn.com": [
        "https://sovrn.com/sellers.json",
        "https://lijit.com/sellers.json",
    ],
}

# CDNs and rebrands accepted as the same seller-ID space. Each was checked against the snapshot: the share of
# publisher-declared IDs found in the served file is recorded in rules/known_patterns.yaml.
# Any other cross-registrable-domain redirect (e.g. criteo.com -> themediagrid.com,
# emxdgt.com -> ssp.cadent.com) is rejected so unrelated seller IDs are not falsely matched.
REDIRECT_ALLOWLIST: dict[str, set[str]] = {
    "adplay.it": {"yieldpro.improvedigital.com"},
    "appnexus.com": {"acdn.adnxs.com", "adnxs.com"},
    "bidmachine.io": {"bidmachine.com"},
    "freewheel.tv": {"freewheel.com"},
    "google.com": {"storage.googleapis.com"},
    "groupm.com": {"wppmedia.com"},
    "imds.tv": {"contango-cdn.technoratimedia.com"},
    "loopme.com": {"loopme.ai"},
    "onetag.com": {"onetag.net"},
    "refinery89.com": {"d14u3rq094fyp8.cloudfront.net"},
    "rtbhouse.com": {"sellers-json.creativecdn.com", "creativecdn.com"},
    "smartadserver.com": {"ced-ns.sascdn.com", "sascdn.com"},
    "sovrn.com": {"lijit.com"},
    "telaria.com": {"tremorhub.com"},
    "venatus.com": {"hb.vntsm.com", "vntsm.com"},
    "wurl.com": {"wurl-adops.s3.amazonaws.com"},
    "xandr.com": {"acdn.adnxs.com", "adnxs.com"},
}


def sellers_urls(system: str) -> list[str]:
    return SELLERS_URLS.get(system, [f"https://{system}/sellers.json", f"https://www.{system}/sellers.json"])


def validate_sellers_url(system: str, final_url: str | None) -> tuple[bool, str]:
    """Verify final_url belongs to `system` (same registrable domain or allow-listed CDN/mirror)."""
    if not final_url:
        return False, "missing_final_url"
    final_host = norm_domain(urlparse(final_url).netloc)
    if not final_host:
        return False, "invalid_final_url"
    sys_norm = norm_domain(system)
    if registrable_domain(final_host) == registrable_domain(sys_norm):
        return True, ""
    allowed = REDIRECT_ALLOWLIST.get(sys_norm, set())
    if final_host in allowed or registrable_domain(final_host) in allowed:
        return True, ""
    return False, f"cross_domain_redirect:{final_host}"


def normalise_seller(system: str, raw: dict) -> dict | None:
    sid = raw.get("seller_id")
    if sid is None or str(sid).strip() == "":
        return None
    st = str(raw.get("seller_type", "")).strip().upper()
    out = {
        "system": system,
        "seller_id": scrub_emails(str(sid).strip()),  # same scrub as ads.txt, so IDs still match
        "seller_type": st if st in SELLER_TYPES else "INVALID",
        "domain": norm_domain(raw.get("domain")),
        "is_confidential": raw.get("is_confidential") in (1, True, "1", "true"),
        "is_passthrough": raw.get("is_passthrough") in (1, True, "1", "true"),
    }
    if st in ("INTERMEDIARY", "BOTH"):
        out["name"] = scrub_emails(str(raw.get("name", "") or ""))[:200]
    return out
