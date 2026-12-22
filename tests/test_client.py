"""HTTP diagnostics must preserve status codes without exposing credentials."""

from contextlib import asynccontextmanager, redirect_stderr, redirect_stdout
from io import StringIO
import json
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

import httpx2 as httpx

from knowledgebridge.client import report_http_error
from knowledgebridge import client as mcp_client


class HTTPDiagnosticsTests(unittest.IsolatedAsyncioTestCase):
    async def test_http_errors_report_status_without_credentials_or_response_body(self):
        for status, hint in (
            (401, "rejected authentication"),
            (403, "Access was denied"),
            (500, "runtime and deployment logs"),
        ):
            with self.subTest(status=status):
                transport = httpx.MockTransport(
                    lambda request: httpx.Response(status, text="private response data")
                )
                output = StringIO()
                with redirect_stderr(output):
                    async with httpx.AsyncClient(
                        transport=transport,
                        headers={"Authorization": "Bearer private-token"},
                        event_hooks={"response": [report_http_error]},
                    ) as client:
                        response = await client.post("https://test.example/mcp?secret=private-query")
                self.assertEqual(response.status_code, status)
                self.assertIn(f"POST returned HTTP {status}", output.getvalue())
                self.assertIn(hint, output.getvalue())
                self.assertNotIn("private", output.getvalue())

    async def test_successful_responses_do_not_print_errors(self):
        request = httpx.Request("POST", "https://test.example/mcp")
        output = StringIO()
        with redirect_stderr(output):
            await report_http_error(httpx.Response(200, request=request))
        self.assertEqual(output.getvalue(), "")


class RepositoryDemoTests(unittest.IsolatedAsyncioTestCase):
    async def test_discovers_then_searches_every_repository_with_its_alias(self):
        catalog = {"kind": "repositories", "repositories": [{"id": "desktop"}, {"id": "api"}]}
        call = AsyncMock(side_effect=[json.dumps(catalog), '{"results": []}', '{"results": []}'])
        session = object()
        with patch.object(mcp_client, "call_tool", call), redirect_stdout(StringIO()):
            await mcp_client.search_repositories(session, query="invoice")
        self.assertEqual(call.await_args_list[0].args[2], {"list_repositories": True})
        self.assertEqual(
            [entry.args[2] for entry in call.await_args_list[1:]],
            [{"repository": alias, "query": "invoice", "max_results": 3} for alias in ("desktop", "api")],
        )

    async def test_explicit_alias_searches_only_selected_repository(self):
        catalog = {"kind": "repositories", "repositories": [{"id": "desktop"}, {"id": "api"}]}
        call = AsyncMock(side_effect=[json.dumps(catalog), '{"results": []}'])
        with patch.object(mcp_client, "call_tool", call), redirect_stdout(StringIO()):
            await mcp_client.search_repositories(object(), repository="api")
        self.assertEqual(call.await_count, 2)
        self.assertEqual(call.await_args.args[2]["repository"], "api")

    async def test_unknown_alias_does_not_search(self):
        call = AsyncMock(return_value='{"kind": "repositories", "repositories": [{"id": "desktop"}]}')
        with patch.object(mcp_client, "call_tool", call):
            with self.assertRaisesRegex(ValueError, "Unknown repository"):
                await mcp_client.search_repositories(object(), repository="unknown")
        self.assertEqual(call.await_count, 1)

    async def test_catalog_error_is_reported_without_searching(self):
        call = AsyncMock(return_value='{"error": "Invalid repository configuration"}')
        output = StringIO()
        with patch.object(mcp_client, "call_tool", call), redirect_stdout(output):
            await mcp_client.search_repositories(object())
        self.assertIn("Invalid repository configuration", output.getvalue())
        self.assertEqual(call.await_count, 1)

    async def test_anonymous_demo_only_calls_discovered_public_tool(self):
        session = SimpleNamespace(list_tools=AsyncMock(return_value=SimpleNamespace(
            tools=[SimpleNamespace(name="get_inventory")],
        )))

        @asynccontextmanager
        async def connect(*args, **kwargs):
            yield session

        call = AsyncMock(return_value='{"available": 24}')
        with patch.object(mcp_client, "connect", connect), patch.object(mcp_client, "call_tool", call), redirect_stdout(StringIO()):
            await mcp_client.main(anonymous=True)
        self.assertEqual(call.await_count, 1)
        self.assertEqual(call.await_args.args[1], "get_inventory")
