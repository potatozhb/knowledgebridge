"""Inventory, order, and Azure DevOps source browsing MCP tools."""

import argparse
import sys
import logging

from pathlib import Path

from dotenv import load_dotenv
from fastmcp import FastMCP

if __package__:
    from .sharedconfig import load_shared_config
else:
    from sharedconfig import load_shared_config

load_shared_config()
load_dotenv(Path(__file__).resolve().parents[1] / ".env", encoding="utf-8-sig")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)

# Keep application INFO logs while suppressing telemetry transport chatter.
logging.getLogger("azure").setLevel(logging.WARNING)
logging.getLogger("opentelemetry").setLevel(logging.WARNING)

# Direct scripts and package imports resolve sibling modules differently.
if __package__:
    from .exampletools import register_tools as register_tools_exampletools
    from .srccode import register_tools as register_tools_srccode
else:
    from exampletools import register_tools as register_tools_exampletools
    from srccode import register_tools as register_tools_srccode


mcp = FastMCP("KnowledgeBridge")

register_tools_exampletools(mcp)
register_tools_srccode(mcp)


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
