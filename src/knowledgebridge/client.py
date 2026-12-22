"""Connect to MCP locally (stdio) or through an optional HTTP endpoint."""

import argparse
from contextlib import asynccontextmanager
import asyncio
import json
import os
import sys
from urllib.parse import urlsplit
import msal

import httpx2 as httpx
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client

from .config import SOURCE_ROOT, load_local_env, load_shared_config

load_shared_config()
load_local_env()

ALLOWED_TOOLS = {"get_inventory", "admin_get_order_status", "explore_source_code"}
_identity_app = None

def acquire_mcp_token() -> str:
    global _identity_app
    tenant_id = os.environ.get("MCP_TENANT_ID")
    client_id = os.environ.get("MCP_CLIENT_ID")
    api_id = os.environ.get("MCP_API_ID")
    scopes = [f"api://{api_id}/access_as_user"]
    if _identity_app is None:
        _identity_app = msal.PublicClientApplication(
            client_id, 
            authority=f"https://login.microsoftonline.com/{tenant_id}"
            )
    accounts = _identity_app.get_accounts()
    result = None

    if len(accounts) == 1:
        result = _identity_app.acquire_token_silent(scopes, account=accounts[0])
    if not result or "access_token" not in result:
        result = _identity_app.acquire_token_interactive(scopes)

    if "access_token" not in result:
        raise RuntimeError("Failed to acquire access token for MCP.")

    return result["access_token"]


async def report_http_error(response: httpx.Response) -> None:
    """Preserve HTTP failure details that the MCP transport otherwise hides."""
    if response.status_code < 400:
        return
    hint = ""
    if response.status_code == 401:
        hint = " The server rejected authentication. Check local MCP_TENANT_ID and MCP_API_ID against the deployed server."
    elif response.status_code == 403:
        hint = " Access was denied. Check App Service access restrictions and authentication settings."
    elif response.status_code >= 500:
        hint = " Check App Service runtime and deployment logs."
    print(
        f"MCP HTTP error: {response.request.method} returned HTTP {response.status_code}.{hint}",
        file=sys.stderr,
    )


@asynccontextmanager
async def connect(url: str | None = None, *, anonymous: bool = False):
    """Yield an initialized session, cleaning up its transport on exit."""
    url = url or os.environ.get("MCP_SERVER_URL")
    print(f"Connecting to MCP at {url or 'local stdio server'}...")
    if url:
        parsed = urlsplit(url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError("MCP_SERVER_URL must be an HTTP(S) URL without embedded credentials")
        if parsed.scheme == "http" and parsed.hostname not in {"localhost", "127.0.0.1", "::1"}:
            raise ValueError("Remote MCP endpoints require HTTPS")
        headers = {}
        if not anonymous:
            token = await asyncio.to_thread(acquire_mcp_token)
            headers["Authorization"] = f"Bearer {token}"
        async with httpx.AsyncClient(
            headers=headers, timeout=90, event_hooks={"response": [report_http_error]}
        ) as http:
            async with streamable_http_client(url, http_client=http) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    yield session
    else:
        parameters = StdioServerParameters(
            command=sys.executable,
            args=["-m", "knowledgebridge.server", "--transport", "stdio"],
            cwd=str(SOURCE_ROOT),
        )
        async with stdio_client(parameters) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                yield session


async def call_tool(session: ClientSession, name: str, arguments: dict) -> str:
    """Call an allowed tool and return a JSON result for the model."""
    if name not in ALLOWED_TOOLS:
        return json.dumps({"error": "Tool is not allowed"})
    if not isinstance(arguments, dict):
        return json.dumps({"error": "Tool arguments must be a JSON object"})
    result = await session.call_tool(name, arguments=arguments)
    if result.is_error:
        return json.dumps({"error": "Tool rejected the request; check its arguments"})
    if result.structured_content is not None:
        return json.dumps(result.structured_content)
    return "\n".join(block.text for block in result.content if block.type == "text")


async def search_repositories(session, *, repository: str | None = None, query: str = "AutoBilling"):
    """Discover aliases, then search the selected repository or each configured one."""
    catalog = json.loads(await call_tool(session, "explore_source_code", {"list_repositories": True}))
    if catalog.get("kind") != "repositories":
        print(json.dumps(catalog))
        return
    aliases = [entry["id"] for entry in catalog["repositories"]]
    if repository is not None:
        if repository not in aliases:
            raise ValueError(f"Unknown repository {repository!r}. Available: {', '.join(aliases)}")
        aliases = [repository]
    for alias in aliases:
        print(f"\nexplore_source_code ({alias}):")
        print(await call_tool(session, "explore_source_code", {
            "repository": alias, "query": query, "max_results": 3,
        }))


async def main(
    url: str | None = None, *, anonymous: bool = False,
    repository: str | None = None, query: str = "AutoBilling",
):
    async with connect(url, anonymous=anonymous) as session:
        tools = (await session.list_tools()).tools
        available = {tool.name for tool in tools}
        print("Available tools:", ", ".join(tool.name for tool in tools))
        for name, arguments in [
            ("get_inventory", {"sku": "KB-100", "warehouse": "SEA"}),
            ("admin_get_order_status", {"order_id": "SO-1002"}),
        ]:
            if name not in available:
                continue
            print(f"\n{name}:")
            print(await call_tool(session, name, arguments))
        if "explore_source_code" in available:
            await search_repositories(session, repository=repository, query=query)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", help="Optional HTTP MCP endpoint; default: local server over stdio")
    parser.add_argument("--anonymous", action="store_true", help="Connect without signing in")
    parser.add_argument("--repository", help="Repository alias to search; default: search each configured repository")
    parser.add_argument("--query", default="UploadSP", help="Source search query; default: AutoBilling")
    args = parser.parse_args()
    asyncio.run(main(args.url, anonymous=args.anonymous, repository=args.repository, query=args.query))
