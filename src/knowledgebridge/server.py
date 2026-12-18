"""Inventory, order, and Azure DevOps source browsing MCP tools."""

import argparse
import logging

from fastmcp import FastMCP

from .middleware.authentication import ToolAuthorizationMiddleware, create_http_auth_middleware
from .config import load_local_env, load_shared_config
from .tools.demo import register_tools as register_demo_tools
from .tools.source_code import register_tools as register_source_code_tools

load_shared_config()
load_local_env()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)

# Keep application INFO logs while suppressing telemetry transport chatter.
logging.getLogger("azure").setLevel(logging.WARNING)
logging.getLogger("opentelemetry").setLevel(logging.WARNING)

mcp = FastMCP(
    "KnowledgeBridge",
    # HTTP middleware verifies optional tokens; tool middleware enforces permissions.
    auth=None,
    middleware=[ToolAuthorizationMiddleware()],
)

register_demo_tools(mcp)
register_source_code_tools(mcp)


def create_http_app():
    return mcp.http_app(
        path="/mcp",
        stateless_http=True,
        json_response=True,
        middleware=create_http_auth_middleware(),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--transport", choices=["http", "streamable-http", "stdio"], default="streamable-http")
    args = parser.parse_args()
    if args.transport == "stdio":
        logging.info("Starting MCP server over stdio...")
        mcp.run(transport="stdio", show_banner=False)
    else:
        logging.info(f"Starting MCP server over {args.transport}...")
        import uvicorn

        uvicorn.run(create_http_app(), host="127.0.0.1", port=8000)
