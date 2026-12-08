"""sellers.json handling (IAB Tech Lab sellers.json 1.0).

Seller IDs are namespaced by the ad system whose sellers.json lists them, so ad-system domains
are never merged by company name (e.g. tremorhub.com and rubiconproject.com belong to the same
company but publish different seller-ID spaces). Two ad-system domains are treated as one file
only when their sellers.json bytes are identical (detected at crawl time).

Privacy: a PUBLISHER-type seller can be a private individual, so seller names are kept only
for INTERMEDIARY / BOTH sellers (businesses that resell inventory). Contact fields are never kept.
"""
from __future__ import annotations

from .adstxt import norm_domain, scrub_emails

SELLER_TYPES = {"PUBLISHER", "INTERMEDIARY", "BOTH"}

# Exchanges whose sellers.json is not at https://<domain>/sellers.json.
SELLERS_URLS = {
    "google.com": ["https://storage.googleapis.com/adx-rtb-dictionaries/sellers.json",
                   "https://realtimebidding.google.com/sellers.json"],
}


def sellers_urls(system: str) -> list[str]:
    return SELLERS_URLS.get(system, [f"https://{system}/sellers.json", f"https://www.{system}/sellers.json"])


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
