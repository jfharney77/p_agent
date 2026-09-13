"""MCP server exposing the two personalization tools over streamable HTTP.

Run:  uv run python mcp_server.py   (serves on http://127.0.0.1:8100/mcp)

Trust boundary: an LLM chooses which tool runs and with which arguments, so
- every call's raw arguments are validated against tools.ToolArgs (strict, no
  extra keys) before the tool function sees them;
- the server binds to a loopback address only;
- every HTTP request must carry `Authorization: Bearer $MCP_TOKEN`.
scripts/ensure_env.sh generates MCP_TOKEN into .env on first start.
"""
import hmac
import ipaddress
import os
import sys

from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from starlette.responses import JSONResponse

from tools import InvalidToolArgs, context_store_blob, search_blob, validate_tool_args

load_dotenv()

MIN_TOKEN_LENGTH = 16


class GuardedFastMCP(FastMCP):
    """FastMCP that validates raw tool arguments before dispatch.

    FastMCP's generated argument models accept extra keys and coerce some
    types; this rejects anything that is not exactly ToolArgs.
    """

    guarded_tools = {"context_store", "search"}

    async def call_tool(self, name, arguments):
        if name in self.guarded_tools:
            try:
                validate_tool_args(arguments)
            except InvalidToolArgs as exc:
                raise ToolError(f"Invalid arguments for {name}: {exc}") from None
        return await super().call_tool(name, arguments)


def check_bind_host(host: str) -> str:
    """Refuse to bind anywhere but loopback."""
    if host == "localhost":
        return host
    try:
        loopback = ipaddress.ip_address(host).is_loopback
    except ValueError:
        loopback = False
    if not loopback:
        raise ValueError(f"MCP_HOST={host!r} is not a loopback address; the tool server only binds to 127.0.0.1")
    return host


class BearerTokenMiddleware:
    """ASGI middleware: reject HTTP requests without the shared token."""

    def __init__(self, app, token: str):
        if not token or len(token) < MIN_TOKEN_LENGTH:
            raise ValueError(f"MCP_TOKEN must be set and at least {MIN_TOKEN_LENGTH} characters")
        self.app = app
        self.expected = f"Bearer {token}".encode()

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            supplied = dict(scope["headers"]).get(b"authorization", b"")
            if not hmac.compare_digest(supplied, self.expected):
                response = JSONResponse({"error": "missing or invalid bearer token"}, status_code=401)
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)


mcp = GuardedFastMCP(
    "personalization-tools",
    host=check_bind_host(os.getenv("MCP_HOST", "127.0.0.1")),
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


def build_http_app(token: str):
    return BearerTokenMiddleware(mcp.streamable_http_app(), token)


if __name__ == "__main__":
    import uvicorn

    try:
        http_app = build_http_app(os.getenv("MCP_TOKEN", ""))
    except ValueError as exc:
        sys.exit(f"mcp_server: {exc}. Run scripts/start_mcp.sh to generate one in .env.")
    uvicorn.run(http_app, host=mcp.settings.host, port=mcp.settings.port)
