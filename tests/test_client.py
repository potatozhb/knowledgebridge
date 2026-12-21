"""HTTP diagnostics must preserve status codes without exposing credentials."""

from contextlib import redirect_stderr
from io import StringIO
import unittest

import httpx2 as httpx

from knowledgebridge.client import report_http_error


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
