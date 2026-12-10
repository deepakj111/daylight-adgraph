"""Replace intermediary names with neutral aliases for recordings and published examples.

Framing rule: in the video and README, businesses other than the site itself, its declared owner/manager and
Google (whose documented Open Bidding pattern is cited by name) appear as "Company A", "Company B", ...
Seller IDs become "id-1", "id-2", ...; seller names and certification IDs are hidden. Real names stay
available through the normal (non-anonymised) output, with evidence, for anyone who runs the tools.
"""
from __future__ import annotations

import re
from typing import Any

from .domains import registrable_domain

KEEP = {"google.com"}
DOMAIN_KEYS = {"paid_entity", "paid_reg", "paid_domain", "first_paid", "business", "pays", "exchange", "system",
               "asi", "owner_domain", "manager_domain"}
ACCOUNT_KEYS = {"account", "initial_account", "key"}
ID_KEYS = {"seller_id", "sid"}
HIDE_KEYS = {"seller_name", "name", "cert_id"}


def _letters(n: int) -> str:
    s = ""
    n += 1
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


class Anonymiser:
    def __init__(self, keep: set[str] | None = None):
        self.keep_regs = {registrable_domain(k) or k for k in (keep or set()) | KEEP}
        self.domains: dict[str, str] = {}
        self.ids: dict[str, str] = {}

    def keep_site(self, *names: str) -> None:
        for n in names:
            if n:
                self.keep_regs.add(registrable_domain(n) or n)

    def domain(self, d: str) -> str:
        if not d or (registrable_domain(d) or d) in self.keep_regs:
            return d
        reg = registrable_domain(d) or d
        if reg not in self.domains:
            self.domains[reg] = f"Company {_letters(len(self.domains))}"
        return self.domains[reg]

    def seller_id(self, sid: str) -> str:
        if not sid:
            return sid
        if sid not in self.ids:
            self.ids[sid] = f"id-{len(self.ids) + 1}"
        return self.ids[sid]

    def account(self, key: str) -> str:
        sys_, _, sid = key.partition("|")
        if (registrable_domain(sys_) or sys_) in self.keep_regs:
            return f"{sys_}|{self.seller_id(sid)}"
        return f"{self.domain(sys_)}|{self.seller_id(sid)}"

    # First pass assigns aliases from structured fields; second pass rewrites everything, including free text.
    def _collect(self, obj: Any, key: str | None = None) -> None:
        if isinstance(obj, dict):
            for k, v in obj.items():
                self._collect(v, k)
        elif isinstance(obj, list):
            for v in obj:
                self._collect(v, key)
        elif isinstance(obj, str):
            if key in DOMAIN_KEYS:
                self.domain(obj)
            elif key in ACCOUNT_KEYS and "|" in obj:
                self.account(obj)
            elif key in ID_KEYS:
                self.seller_id(obj)

    def _text(self, s: str) -> str:
        if self._id_re is not None:
            s = self._id_re.sub(lambda m: m.group(1) + self.ids[m.group(2)], s)
        if self._domain_re is not None:
            s = self._domain_re.sub(lambda m: self.domain(m.group(0)), s)
        return s

    def _rewrite(self, obj: Any, key: str | None = None) -> Any:
        if isinstance(obj, dict):
            return {k: self._rewrite(v, k) for k, v in obj.items()}
        if isinstance(obj, list):
            return [self._rewrite(v, key) for v in obj]
        if not isinstance(obj, str):
            return obj
        if key in HIDE_KEYS:
            return "[hidden]" if obj else obj
        if key in DOMAIN_KEYS:
            return self.domain(obj)
        if key in ACCOUNT_KEYS and "|" in obj:
            return self.account(obj)
        if key in ID_KEYS:
            return self.seller_id(obj)
        return self._text(obj)

    def apply(self, *reports: dict[str, Any]) -> list[dict[str, Any]]:
        for r in reports:
            # explain_domain returns managers as {"domain", "country"} dicts; other reports may use plain names.
            managers = [m.get("domain", "") if isinstance(m, dict) else m for m in (r.get("managers") or [])]
            self.keep_site(r.get("site", ""), *(r.get("owners") or []), *managers)
        for r in reports:
            self._collect(r)
        # Free-text replacement (evidence strings, notes, path node lists): seller IDs after "|" or "account ",
        # then any aliased domain or subdomain as a whole word.
        names = sorted(self.domains, key=len, reverse=True)
        self._domain_re = (re.compile(r"(?<![\w.-])(?:[\w-]+\.)*(?:" + "|".join(map(re.escape, names)) + r")(?![\w-])")
                           if names else None)
        ids = sorted(self.ids, key=len, reverse=True)
        self._id_re = (re.compile(r"(\||account )(" + "|".join(map(re.escape, ids)) + r")(?![\w-])") if ids else None)
        return [self._rewrite(r) for r in reports]
