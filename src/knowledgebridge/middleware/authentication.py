import os

from fastmcp.server.auth.providers.jwt import JWTVerifier
from fastmcp.exceptions import ToolError
from fastmcp.server.dependencies import get_access_token
from fastmcp.server.middleware import Middleware
from mcp.server.auth.middleware.auth_context import AuthContextMiddleware
from mcp.server.auth.middleware.bearer_auth import BearerAuthBackend
from starlette.authentication import AuthenticationError
from starlette.middleware import Middleware as HTTPMiddleware
from starlette.middleware.authentication import AuthenticationMiddleware
from starlette.responses import JSONResponse


class OptionalBearerAuthBackend(BearerAuthBackend):
    """Allow absent credentials, but reject supplied credentials that fail validation."""

    async def authenticate(self, conn):
        if "authorization" not in conn.headers:
            return None
        result = await super().authenticate(conn)
        if result is None:
            raise AuthenticationError("Invalid or expired bearer token")
        return result


def authentication_error(conn, exc):
    return JSONResponse(
        {"error": "invalid_token"},
        status_code=401,
        headers={"WWW-Authenticate": 'Bearer error="invalid_token"'},
    )


def create_http_auth_middleware():
    return [
        HTTPMiddleware(
            AuthenticationMiddleware,
            backend=OptionalBearerAuthBackend(create_authenticator()),
            on_error=authentication_error,
        ),
        HTTPMiddleware(AuthContextMiddleware),
    ]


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


ADMIN_GROUPS = {
    "7254ab60-7933-449b-a1ae-a44ed174b888", #joe user id
    "example_id"
}

PUBLIC_TOOLS = {"get_inventory"}

ADMIN_TOOLS = {    
    "admin_get_order_status"
}

USER_TOOLS = {
    "explore_source_code"
}


def get_allowed_tools():
    token = get_access_token()

    if token is None:
        return PUBLIC_TOOLS.copy()

    claims = token.claims or {}

    if claims.get("tid") != os.environ["MCP_TENANT_ID"]:
        return set()

    caller_id = claims.get("oid")
    if not isinstance(caller_id, str):
        return PUBLIC_TOOLS.copy()

    if caller_id in ADMIN_GROUPS:
        return PUBLIC_TOOLS | ADMIN_TOOLS | USER_TOOLS
    
    return PUBLIC_TOOLS | USER_TOOLS


class ToolAuthorizationMiddleware(Middleware):
    async def on_list_tools(self, context, call_next):
        tools = await call_next(context)
        allowed = get_allowed_tools()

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
