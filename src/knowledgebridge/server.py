"""Inventory, order, and Azure DevOps source browsing MCP tools."""

import argparse
import logging

from fastmcp import FastMCP

from .middleware.authentication import ToolAuthorizationMiddleware, create_authenticator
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
    auth=create_authenticator(),
    middleware=[ToolAuthorizationMiddleware()],
)

register_demo_tools(mcp)
register_source_code_tools(mcp)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--transport", choices=["http", "streamable-http", "stdio"], default="streamable-http")
    args = parser.parse_args()
    if args.transport == "stdio":
        logging.info("Starting MCP server over stdio...")
        mcp.run(transport="stdio", show_banner=False)
    else:
        logging.info(f"Starting MCP server over {args.transport}...")
        mcp.run(
            transport="http", host="127.0.0.1", port=8000,
            stateless_http=True, json_response=True, show_banner=False,
        )
