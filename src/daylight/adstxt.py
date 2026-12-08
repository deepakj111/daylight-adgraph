"""Parse ads.txt / app-ads.txt files (IAB Tech Lab ads.txt 1.1).

A record line is: <ad system domain>, <seller account id>, <DIRECT|RESELLER>[, <cert authority id>][;extension]
A variable line is: <NAME>=<value>   (OWNERDOMAIN, MANAGERDOMAIN, CONTACT, SUBDOMAIN, INVENTORYPARTNERDOMAIN)

Privacy: CONTACT values can hold personal e-mail addresses or phone numbers, so they are
dropped at parse time and never stored.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

RELATIONSHIPS = {"DIRECT", "RESELLER"}
KEPT_VARIABLES = {"OWNERDOMAIN", "MANAGERDOMAIN", "SUBDOMAIN", "INVENTORYPARTNERDOMAIN"}
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,})")


def scrub_emails(value: str) -> str:
    """Privacy: free-text fields (seller IDs, names) sometimes contain someone's email address.
    Keep the domain (a business identifier) and drop the personal part: a.person@corp.com -> [redacted]@corp.com."""
    return _EMAIL.sub(r"[redacted]@\1", value) if value and "@" in value else value


def norm_domain(value: str | None) -> str:
    """Lower-case a domain and strip scheme, path, port and a leading 'www.'.
    An email address given where a domain belongs is reduced to its domain part."""
    s = (value or "").strip().lower()
    if "@" in s:
        s = s.rsplit("@", 1)[1]
    for prefix in ("https://", "http://"):
        if s.startswith(prefix):
            s = s[len(prefix):]
    s = s.split("/")[0].split(":")[0].strip().rstrip(".")
    return s[4:] if s.startswith("www.") else s


@dataclass
class Record:
    ad_system: str
    seller_id: str
    relationship: str  # DIRECT | RESELLER
    cert_id: str = ""


@dataclass
class AdsTxt:
    records: list[Record] = field(default_factory=list)
    variables: dict[str, list[str]] = field(default_factory=dict)
    invalid_lines: int = 0

    def owners(self) -> list[str]:
        return [norm_domain(v) for v in self.variables.get("OWNERDOMAIN", []) if norm_domain(v)]

    def managers(self) -> list[dict]:
        """MANAGERDOMAIN=<domain>[,<ISO country>]  (country-scoped managers are allowed)."""
        out = []
        for v in self.variables.get("MANAGERDOMAIN", []):
            parts = [p.strip() for p in v.split(",")]
            if norm_domain(parts[0]):
                out.append({"domain": norm_domain(parts[0]), "country": parts[1].upper() if len(parts) > 1 else ""})
        return out


def looks_like_html(text: str) -> bool:
    head = text.lstrip()[:512].lower()
    return head.startswith("<!doctype") or "<html" in head or "<head" in head or "<body" in head


def parse(text: str) -> AdsTxt:
    out = AdsTxt()
    if text.startswith("﻿"):
        text = text[1:]
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        # Variable lines have '=' before any comma.
        eq, comma = line.find("="), line.find(",")
        if eq > 0 and (comma == -1 or eq < comma):
            name, value = line[:eq].strip().upper(), line[eq + 1:].strip()
            if name in KEPT_VARIABLES and value:
                out.variables.setdefault(name, []).append(value)
            continue
        line = line.split(";", 1)[0]  # drop extension field
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 3:
            out.invalid_lines += 1
            continue
        ad_system, seller_id, rel = norm_domain(parts[0]), scrub_emails(parts[1].strip().strip('"')), parts[2].strip().upper()
        if not ad_system or "." not in ad_system or not seller_id or rel not in RELATIONSHIPS:
            out.invalid_lines += 1
            continue
        out.records.append(Record(ad_system, seller_id, rel, scrub_emails(parts[3].strip()) if len(parts) > 3 else ""))
    return out
