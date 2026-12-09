"""Compare the two independent labellers (Gemini, Claude sub-agent) with each other and with Daylight.

Usage: python scripts/compare_labellers.py [validation/labels_second_pass.json]
"""
import collections
import json
import sys
from pathlib import Path

repo = str(Path(__file__).resolve().parent.parent / "validation") + "/"
a = {r["id"]: r for r in json.load(open(repo + "sample_blind.json"))}
p = {r["id"]: r for r in json.load(open(repo + "sample_expected.json"))}
b = {r["id"]: r for r in json.load(open(sys.argv[1] if len(sys.argv) > 1 else repo + "labels_second_pass.json"))}
assert len(b) == 120, len(b)
ab = sum(a[i]["hand_label"] == b[i]["label"] for i in a)
bp = sum(b[i]["label"] == p[i]["predicted_class"] for i in a)
bp_alt = sum(p[i]["predicted_class"] in (b[i]["label"], b[i].get("alt_label")) for i in a)
print(f"Gemini vs second pass: {ab}/120; second pass vs Daylight: {bp}/120; second pass (label or alt_label) vs Daylight: {bp_alt}/120")
labels = sorted(set(x["predicted_class"] for x in p.values()))
k = collections.Counter(a[i]["hand_label"] for i in a); kb = collections.Counter(b[i]["label"] for i in a)
pe = sum(k[c]*kb[c] for c in set(k)|set(kb))/120**2; po = ab/120
print("Cohen kappa, Gemini vs second pass:", round((po-pe)/(1-pe), 3))
for i in sorted(a):
    if len({a[i]["hand_label"], b[i]["label"], p[i]["predicted_class"]}) > 1 or b[i].get("alt_label"):
        print(i, a[i]["site"], a[i]["system"], "| gemini", a[i]["hand_label"], "| second", b[i]["label"], "alt", b[i].get("alt_label"), "| daylight", p[i]["predicted_class"], "|", b[i]["reason"])
