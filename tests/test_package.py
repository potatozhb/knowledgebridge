"""Regression checks for package paths, configuration, and tool registration."""

import importlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from knowledgebridge import config


class ConfigurationTests(unittest.TestCase):
    def test_repository_object_is_serialized_without_overriding_environment(self):
        repositories = {"desktop": {"repository": "Desktop"}}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "sharedconf.json"
            path.write_text(json.dumps({"SOURCE_REPOSITORIES_JSON": repositories}), encoding="utf-8")
            with patch.dict(os.environ, {}, clear=True):
                config.load_shared_config(path)
                self.assertEqual(json.loads(os.environ["SOURCE_REPOSITORIES_JSON"]), repositories)
                os.environ["SOURCE_REPOSITORIES_JSON"] = '{"existing": {}}'
                config.load_shared_config(path)
                self.assertEqual(os.environ["SOURCE_REPOSITORIES_JSON"], '{"existing": {}}')

    def test_local_paths_still_point_to_source_and_repository(self):
        root = Path(__file__).resolve().parents[1]
        self.assertEqual(config.SOURCE_ROOT, root / "src")
        self.assertEqual(config.PROJECT_ROOT, root)

    def test_shared_config_preserves_environment_and_ignores_unknown_keys(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "sharedconf.json"
            path.write_text(json.dumps({
                "MCP_TENANT_ID": "from-file",
                "MCP_API_ID": "client",
                "UNKNOWN_SETTING": "ignored",
            }), encoding="utf-8-sig")
            with patch.dict(os.environ, {"MCP_TENANT_ID": "explicit"}, clear=True):
                config.load_shared_config(path)
                self.assertEqual(os.environ["MCP_TENANT_ID"], "explicit")
                self.assertEqual(os.environ["MCP_API_ID"], "client")
                self.assertNotIn("UNKNOWN_SETTING", os.environ)


class PackageTests(unittest.IsolatedAsyncioTestCase):
    async def test_stdio_launch_from_repository_root(self):
        from knowledgebridge.client import connect

        with patch.dict(os.environ, {
            "MCP_SERVER_URL": "",
            "MCP_TENANT_ID": "00000000-0000-0000-0000-000000000001",
            "MCP_API_ID": "00000000-0000-0000-0000-000000000002",
        }):
            async with connect() as session:
                # Stdio provides no JWT; only public demo tools are available.
                self.assertEqual(
                    {tool.name for tool in (await session.list_tools()).tools},
                    {"get_inventory"},
                )

    async def test_app_import_and_registered_tool_calls(self):
        from fastmcp import Client
        from knowledgebridge.middleware import authentication

        # Test package wiring without reading local credentials or contacting Entra.
        with patch.object(config, "load_shared_config"), patch.object(config, "load_local_env"), patch.object(authentication, "create_authenticator", return_value=None):
            server = importlib.import_module("knowledgebridge.server")
            app = importlib.import_module("knowledgebridge.app")
            self.assertIsNotNone(app.app)
        allowed = {"get_inventory", "admin_get_order_status", "explore_source_code"}
        with patch.object(authentication, "get_allowed_tools", return_value=allowed):
            async with Client(server.mcp) as client:
                self.assertEqual({tool.name for tool in await client.list_tools()}, allowed)
                result = await client.call_tool("get_inventory", {"sku": "KB-100", "warehouse": "SEA"})
                self.assertEqual(result.data["available"], 24)
                result = await client.call_tool("admin_get_order_status", {"order_id": "SO-1002"})
                self.assertEqual(result.data["status"], "shipped")
        # The reorganization must preserve denial for unauthenticated callers.
        with patch.object(authentication, "get_allowed_tools", return_value=set()):
            async with Client(server.mcp) as client:
                self.assertEqual(await client.list_tools(), [])


if __name__ == "__main__":
    unittest.main()
