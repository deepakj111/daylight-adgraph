"""Tests for Daylight's MCP server and HTML money-map visualizer."""
from __future__ import annotations

import asyncio
import gzip
import json
import os
import shutil
from pathlib import Path

import pytest

from daylight.build import build
from daylight.mcp_server import create_server
from daylight.viz import render_domain_html


def _write_gz(path: Path, rows: list[dict]) -> None:
    with gzip.open(path, "wt", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")


def test_mcp_server_and_viz(tmp_path: Path):
    relate_bin = shutil.which("relate") or str(Path.home() / ".local" / "bin" / "relate")
    if not os.path.exists(relate_bin):
        pytest.skip("relate binary not installed")

    snap = tmp_path / "snap"
    snap.mkdir()
    _write_gz(snap / "publishers.jsonl.gz", [
        {"domain": "example.org", "rank": 10, "owners": ["parent.com"], "managers": [], "files": []},
    ])
    _write_gz(snap / "declarations.jsonl.gz", [
        {"domain": "example.org", "file": "ads", "system": "ex.com", "seller_id": "1", "relationship": "DIRECT", "cert_id": ""},
        {"domain": "example.org", "file": "ads", "system": "ex.com", "seller_id": "2", "relationship": "DIRECT", "cert_id": ""},
    ])
    _write_gz(snap / "sellers.jsonl.gz", [
        {"system": "ex.com", "seller_id": "1", "seller_type": "PUBLISHER", "domain": "parent.com", "is_confidential": False, "is_passthrough": False},
        {"system": "ex.com", "seller_id": "2", "seller_type": "INTERMEDIARY", "domain": "vendor.net", "is_confidential": False, "is_passthrough": False, "name": "Vendor"},
    ])
    _write_gz(snap / "systems.jsonl.gz", [
        {"system": "ex.com", "available": True, "references": 2, "final_url": "https://ex.com/sellers.json", "sellers_total": 2},
    ])
    (snap / "manifest.json").write_text(json.dumps({"snapshot_date": "2026-12-08"}))

    db_path = tmp_path / "test.rl"
    build(str(snap), str(db_path), str(tmp_path / "work"), relate_bin=relate_bin)

    srv = create_server(str(db_path))

    async def _run():
        tools = await srv.list_tools()
        names = {t.name for t in tools}
        assert {"explain_domain", "verify_path", "top_root_causes", "resale_chain", "reverse_claims", "graph_stats"} <= names

        res_ex = await srv.call_tool("explain_domain", {"site": "example.org", "include_clean": True})
        ex_data = json.loads(res_ex.content[0].text)
        assert ex_data["counts"]["owner_explained"] == 1
        assert ex_data["counts"]["vendor_declared_direct"] == 1

        res_st = await srv.call_tool("graph_stats", {})
        st_data = json.loads(res_st.content[0].text)
        assert st_data["direct_total"] == 2

        html_doc = render_domain_html(ex_data)
        assert "Daylight Money Map: example.org" in html_doc
        assert "vendor.net" in html_doc

    asyncio.run(_run())
