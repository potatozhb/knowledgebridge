"""Exercise optional authentication through the production HTTP app."""

import importlib
import os
import time
import unittest
from unittest.mock import patch

from fastmcp.server.auth.providers.jwt import JWTVerifier
from joserfc import jwt
from joserfc.jwk import RSAKey
from starlette.testclient import TestClient

from knowledgebridge import config
from knowledgebridge.middleware import authentication


class OptionalAuthenticationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.key = RSAKey.generate_key()
        cls.verifier = JWTVerifier(
            public_key=cls.key.as_pem(private=False),
            issuer="https://test.example/issuer",
            audience="test-api",
            algorithm="RS256",
        )
        with patch.object(config, "load_shared_config"), patch.object(config, "load_local_env"):
            cls.server = importlib.import_module("knowledgebridge.server")

    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"MCP_TENANT_ID": "test-tenant"}))
        self.enterContext(patch.object(authentication, "ADMIN_GROUPS", {"admin-user"}))
        self.enterContext(patch.object(authentication, "create_authenticator", return_value=self.verifier))
        self.client = self.enterContext(TestClient(self.server.create_http_app()))

    def token(self, **overrides):
        claims = {
            "iss": "https://test.example/issuer", "aud": "test-api",
            "sub": "test-subject", "tid": "test-tenant", "oid": "authorized-user",
            "exp": int(time.time()) + 300,
            **overrides,
        }
        return jwt.encode({"alg": "RS256"}, claims, self.key)

    def request(self, method="tools/list", params=None, authorization=None):
        headers = {"Accept": "application/json, text/event-stream"}
        if authorization is not None:
            headers["Authorization"] = authorization
        return self.client.post("/mcp", headers=headers, json={
            "jsonrpc": "2.0", "id": 1, "method": method, "params": params or {},
        })

    def test_anonymous_can_list_and_call_public_tools_but_not_private_tool(self):
        response = self.request()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            {tool["name"] for tool in response.json()["result"]["tools"]},
            {"get_inventory"},
        )
        response = self.request("tools/call", {"name": "get_inventory", "arguments": {"sku": "KB-100"}})
        self.assertFalse(response.json()["result"].get("isError", False))
        response = self.request("tools/call", {"name": "explore_source_code", "arguments": {"path": "/"}})
        self.assertTrue(response.json()["result"]["isError"])
        response = self.request("tools/call", {"name": "admin_get_order_status", "arguments": {"order_id": "SO-1002"}})
        self.assertTrue(response.json()["result"]["isError"])

    def test_authorized_user_sees_public_and_private_tools(self):
        response = self.request(authorization=f"Bearer {self.token()}")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            {tool["name"] for tool in response.json()["result"]["tools"]},
            {"get_inventory", "explore_source_code"},
        )
        # Switching to an anonymous request must not retain this user's permissions.
        response = self.request()
        self.assertEqual(
            {tool["name"] for tool in response.json()["result"]["tools"]},
            {"get_inventory"},
        )

    def test_non_admin_user_gets_user_tools_but_cannot_call_admin_tool(self):
        header = f"Bearer {self.token(oid='unlisted-user')}"
        response = self.request(authorization=header)
        self.assertEqual(
            {tool["name"] for tool in response.json()["result"]["tools"]},
            {"get_inventory", "explore_source_code"},
        )
        response = self.request("tools/call", {"name": "admin_get_order_status", "arguments": {"order_id": "SO-1002"}}, header)
        self.assertTrue(response.json()["result"]["isError"])

    def test_admin_can_list_and_call_admin_tool(self):
        header = f"Bearer {self.token(oid='admin-user')}"
        response = self.request(authorization=header)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            {tool["name"] for tool in response.json()["result"]["tools"]},
            {"get_inventory", "explore_source_code", "admin_get_order_status"},
        )
        response = self.request("tools/call", {"name": "admin_get_order_status", "arguments": {"order_id": "SO-1002"}}, header)
        self.assertFalse(response.json()["result"].get("isError", False))
        self.assertEqual(response.json()["result"]["structuredContent"]["status"], "shipped")
        # Admin permissions must not leak into a subsequent anonymous request.
        response = self.request()
        self.assertEqual(
            {tool["name"] for tool in response.json()["result"]["tools"]},
            {"get_inventory"},
        )

    def test_missing_or_non_string_object_id_gets_only_public_tools(self):
        for caller_id in (None, 123):
            with self.subTest(caller_id=caller_id):
                header = f"Bearer {self.token(oid=caller_id)}"
                response = self.request(authorization=header)
                self.assertEqual(
                    {tool["name"] for tool in response.json()["result"]["tools"]},
                    {"get_inventory"},
                )
                response = self.request("tools/call", {"name": "explore_source_code", "arguments": {"path": "/"}}, header)
                self.assertTrue(response.json()["result"]["isError"])

    def test_invalid_credentials_are_rejected_instead_of_becoming_anonymous(self):
        for header in (
            "Bearer invalid", "Bearer ", "Basic credentials", "",
            f"Bearer {self.token(exp=int(time.time()) - 300)}",
            f"Bearer {self.token(aud='wrong-api')}",
            f"Bearer {self.token(iss='https://wrong.example/issuer')}",
        ):
            with self.subTest(header_type=header.split(' ', 1)[0]):
                response = self.request(authorization=header)
                self.assertEqual(response.status_code, 401)
                self.assertIn("Bearer", response.headers["WWW-Authenticate"])

    def test_wrong_tenant_cannot_use_private_tools(self):
        header = f"Bearer {self.token(tid='other-tenant', oid='admin-user')}"
        response = self.request(authorization=header)
        self.assertEqual(response.json()["result"]["tools"], [])
        response = self.request("tools/call", {"name": "admin_get_order_status", "arguments": {"order_id": "SO-1002"}}, header)
        self.assertTrue(response.json()["result"]["isError"])
