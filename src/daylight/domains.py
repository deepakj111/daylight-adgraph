"""Registrable domain (eTLD+1) resolution using a bundled Public Suffix List."""
from __future__ import annotations

from functools import lru_cache
from importlib import resources


@lru_cache(maxsize=1)
def _load_psl() -> tuple[frozenset[str], frozenset[str], frozenset[str]]:
    """Return (exact_rules, wildcard_rules, exception_rules) from the bundled PSL."""
    exact: set[str] = set()
    wildcards: set[str] = set()
    exceptions: set[str] = set()
    raw = resources.files("daylight").joinpath("data/public_suffix_list.dat").read_text(encoding="utf-8")
    for line in raw.splitlines():
        line = line.strip()
        if not line or line.startswith("//"):
            continue
        rule = line.split()[0].lower()
        if rule.startswith("!"):
            exceptions.add(rule[1:])
        elif rule.startswith("*."):
            wildcards.add(rule[2:])
        else:
            exact.add(rule)
    return frozenset(exact), frozenset(wildcards), frozenset(exceptions)


def registrable_domain(host: str | None) -> str:
    """Return the eTLD+1 (registrable domain) for a normalized hostname.

    Examples:
      sport.news-a.co.uk -> news-a.co.uk
      www.bbc.co.uk      -> bbc.co.uk
      cnn.com            -> cnn.com
    """
    h = (host or "").strip().lower().rstrip(".")
    if not h or "." not in h:
        return h
    labels = [p for p in h.split(".") if p]
    if len(labels) <= 1:
        return h

    exact, wildcards, exceptions = _load_psl()
    best_len = 1  # implicit '*' rule matches the TLD (1 label)

    for i in range(len(labels)):
        candidate = ".".join(labels[i:])
        if candidate in exceptions:
            best_len = len(labels) - i - 1
            break
        if candidate in exact:
            best_len = max(best_len, len(labels) - i)
        if i + 1 < len(labels):
            parent = ".".join(labels[i + 1 :])
            if parent in wildcards:
                best_len = max(best_len, len(labels) - i)

    if len(labels) <= best_len:
        return h
    return ".".join(labels[-(best_len + 1) :])
