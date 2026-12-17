import os

from fastmcp.server.auth.providers.jwt import JWTVerifier
from fastmcp.exceptions import ToolError
from fastmcp.server.dependencies import get_access_token
from fastmcp.server.middleware import Middleware


def create_authenticator():
    tenant_id = os.environ.get("MCP_TENANT_ID")
    client_id = os.environ.get("MCP_API_ID")
    if not tenant_id or not client_id:
        raise ValueError("MCP_TENANT_ID and MCP_API_ID must be set in the environment.")

    return JWTVerifier(
        jwks_uri=f"https://login.microsoftonline.com/{tenant_id}/discovery/v2.0/keys",
        issuer=f"https://login.microsoftonline.com/{tenant_id}/v2.0",
        audience=client_id,
        algorithm="RS256",
    )

TOOL_PERMISSIONS = {
    "example_id":{
        "get_inventory",
        "get_order_status",
    },
    "7254ab60-7933-449b-a1ae-a44ed174b888": {# joe user id
        "get_inventory",
        "get_order_status",
        "explore_source_code",
    },
}

def get_allowed_tools():
    token = get_access_token()

    if token is None:
        return set()

    claims = token.claims or {}

    if claims.get("tid") != os.environ["MCP_TENANT_ID"]:
        return set()

    caller_id = claims.get("oid")
    print(f"Caller ID: {caller_id}")
    if not isinstance(caller_id, str):
        return set()

    return TOOL_PERMISSIONS.get(caller_id, set())


class ToolAuthorizationMiddleware(Middleware):
    async def on_list_tools(self, context, call_next):
        tools = await call_next(context)
        allowed = get_allowed_tools()

        print(f"Allowed tools for caller: {allowed}")
        return [
            tool for tool in tools
            if tool.name in allowed
        ]

    async def on_call_tool(self, context, call_next):
        if context.message.name not in get_allowed_tools():
            raise ToolError(
                "You do not have permission to call this tool."
            )

        return await call_next(context)