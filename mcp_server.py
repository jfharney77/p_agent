"""MCP server exposing the two personalization tools over streamable HTTP.

Run:  uv run python mcp_server.py   (serves on http://localhost:8100/mcp)
"""
import os

from mcp.server.fastmcp import FastMCP

from tools import context_store_blob, search_blob

mcp = FastMCP(
    "personalization-tools",
    host=os.getenv("MCP_HOST", "127.0.0.1"),
    port=int(os.getenv("MCP_PORT", "8100")),
)


@mcp.tool()
def context_store(service_tag: str, visit_id: str, begin_date: str, end_date: str) -> str:
    """Retrieve the customer's personalization metrics and their support
    journey so far for this product. Returns a large text blob."""
    return context_store_blob(service_tag, visit_id, begin_date, end_date)


@mcp.tool()
def search(service_tag: str, visit_id: str, begin_date: str, end_date: str) -> str:
    """Search support knowledge relevant to this customer and product.
    Returns a large text blob of candidate content."""
    return search_blob(service_tag, visit_id, begin_date, end_date)


if __name__ == "__main__":
    mcp.run(transport="streamable-http")
