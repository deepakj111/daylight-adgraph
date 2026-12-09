"""Read-only MCP server exposing Daylight's Relate supply-chain tools."""
from __future__ import annotations

import atexit
import os
from typing import Any

from mcp.server.mcpserver import MCPServer

from .queries import (
    explain_domain as _explain_domain,
    graph_stats as _graph_stats,
    open_db,
    resale_chain as _resale_chain,
    reverse_claims as _reverse_claims,
    top_root_causes as _top_root_causes,
    verify_path as _verify_path,
)

DEFAULT_DB = os.environ.get("DAYLIGHT_DB", "data/daylight.rl")
_DB_POOL: dict[str, Any] = {}


def _close_all_dbs() -> None:
    for conn in list(_DB_POOL.values()):
        try:
            conn.close()
        except Exception:
            pass
    _DB_POOL.clear()


atexit.register(_close_all_dbs)


def _get_db(db_path: str):
    conn = _DB_POOL.get(db_path)
    if conn is None:
        conn = open_db(db_path)
        _DB_POOL[db_path] = conn
    return conn


def create_server(db_path: str = DEFAULT_DB) -> MCPServer:
    """Create a read-only Daylight MCP server bound to `db_path`."""
    mcp = MCPServer(
        name="daylight",
        instructions=(
            "Follow the ad money through public ads.txt, app-ads.txt, and sellers.json "
            "records stored in Relate. All answers report public-record facts with evidence paths."
        ),
    )

    @mcp.tool()
    def explain_domain(site: str, limit: int = 25, include_clean: bool = False) -> dict[str, Any]:
        """Classify a website's DIRECT ads.txt declarations using sellers.json and OWNERDOMAIN/MANAGERDOMAIN, returning evidence paths."""
        return _explain_domain(_get_db(db_path), site=site, limit=limit, include_clean=include_clean)

    @mcp.tool()
    def verify_path(site: str, schain: list[dict[str, Any]]) -> dict[str, Any]:
        """Verify an OpenRTB SupplyChain (schain) for `site` against the Relate graph. `schain` is the nodes array
        [{asi, sid, hp}] in spec order: node 0 is the inventory owner's seller account, each later node is the
        account through which the next exchange pays the operator of the previous node's exchange."""
        return _verify_path(_get_db(db_path), site=site, schain=schain)

    @mcp.tool()
    def top_root_causes(limit: int = 15, include_known_patterns: bool = False) -> dict[str, Any]:
        """Roll up non-clean DIRECT lines across all publishers to the controlling paid entities."""
        return _top_root_causes(_get_db(db_path), limit=limit, include_known_patterns=include_known_patterns)

    @mcp.tool()
    def resale_chain(site: str, max_depth: int = 2, limit: int = 20) -> dict[str, Any]:
        """Money trails for `site`: for each business an exchange pays for the site's ads.txt lines, find how that
        business pays the site (or its declared owner/manager) through its own exchange, 1-2 hops (Cypher 25 QPP).
        Trails are routes the public records allow, not observed transactions."""
        return _resale_chain(_get_db(db_path), site=site, max_depth=max_depth, limit=limit)

    @mcp.tool()
    def reverse_claims(site: str, limit: int = 25) -> dict[str, Any]:
        """Find PUBLISHER/BOTH accounts in sellers.json paid to `site` that are not declared in `site`'s ads.txt."""
        return _reverse_claims(_get_db(db_path), site=site, limit=limit)

    @mcp.tool()
    def graph_stats() -> dict[str, Any]:
        """Return snapshot totals, system coverage, and DIRECT classification counts across the graph."""
        return _graph_stats(_get_db(db_path))

    return mcp


def main(db_path: str | None = None) -> None:
    server = create_server(db_path or DEFAULT_DB)
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
