"""Stub entry point for the future MCP server (budget, handoff, handoff-request tools).

Out of scope for v0. Kept so the ``agent-router-mcp`` entry point and package layout are
stable and the MCP can ship later without restructuring.
"""

from __future__ import annotations

import sys


def main() -> None:
    print("agent-router-mcp: the MCP server is not implemented in v0.", file=sys.stderr)
    sys.exit(2)
