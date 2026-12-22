"""Repository discovery and routing without contacting Azure DevOps."""

import json
import base64
import os
import unittest
from unittest.mock import AsyncMock, patch

from fastmcp import Client, FastMCP
import httpx2 as httpx

from knowledgebridge.tools import source_code


REPOSITORIES = {
    "desktop": {
        "organization": "test-org", "project": "Desktop Project",
        "repository": "Desktop", "branch": "main", "description": "Desktop UI",
    },
    "billing": {
        "organization": "other-org", "project": "Billing Project",
        "repository": "Billing API", "branch": "release", "description": "Billing services",
    },
}


class SourceRepositoryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {
            "SOURCE_REPOSITORIES_JSON": json.dumps(REPOSITORIES),
            "AZURE_DEVOPS_PAT": "test-secret",
        }, clear=True))
        self.mcp = FastMCP("source-tests")
        source_code.register_tools(self.mcp)
        self.fetch = self.enterContext(patch.object(source_code, "_get_json", new_callable=AsyncMock))

    async def call(self, **arguments):
        async with Client(self.mcp) as client:
            return (await client.call_tool("explore_source_code", arguments)).data

    async def test_catalog_and_ambiguous_calls_do_not_make_network_requests(self):
        for arguments in ({"list_repositories": True}, {"query": "billing"}):
            with self.subTest(arguments=arguments):
                result = await self.call(**arguments)
                self.assertEqual(result["kind"], "repositories")
                self.assertEqual({repo["id"] for repo in result["repositories"]}, {"desktop", "billing"})
                self.assertEqual(result["repositories"][0]["description"], "Desktop UI")
                self.assertNotIn("test-secret", json.dumps(result))
        self.fetch.assert_not_awaited()

    async def test_search_routes_to_selected_repository_and_pins_content_commit(self):
        self.fetch.side_effect = [
            {"id": "billing-id", "name": "Billing API", "project": {"name": "Billing Project"}},
            {"count": 1, "results": [{
                "repository": {"id": "billing-id"}, "path": "/billing.py",
                "versions": [{"branchName": "release", "changeId": "commit-1"}],
            }]},
            {"content": "invoice = True"},
        ]
        result = await self.call(repository="billing", query="invoice")
        self.assertEqual(result["repository_alias"], "billing")
        self.assertEqual(result["branch"], "release")
        self.assertEqual(result["results"][0]["commit"], "commit-1")
        calls = self.fetch.await_args_list
        self.assertIn("/other-org/Billing%20Project/_apis/git/repositories/Billing%20API", calls[0].args[1])
        self.assertIn("https://almsearch.dev.azure.com/other-org/Billing%20Project/", calls[1].args[1])
        self.assertEqual(calls[1].kwargs["body"]["filters"]["Repository"], ["Billing API"])
        self.assertEqual(calls[2].args[2]["versionDescriptor.version"], "commit-1")

    async def test_file_and_folder_reads_use_selected_repository(self):
        for folder in (False, True):
            with self.subTest(folder=folder):
                self.fetch.reset_mock()
                self.fetch.side_effect = [
                    {"isFolder": folder, "commitId": "commit-2"},
                    {"value": [{"path": "/child.py", "isFolder": False}]} if folder
                    else {"content": "first\nsecond", "commitId": "commit-2"},
                ]
                result = await self.call(repository="desktop", path="/" if folder else "/child.py")
                self.assertEqual(result["repository_alias"], "desktop")
                self.assertEqual(result["kind"], "folder" if folder else "file")
                for call in self.fetch.await_args_list:
                    self.assertIn("/test-org/Desktop%20Project/_apis/git/repositories/Desktop/items", call.args[1])
                self.assertEqual(self.fetch.await_args_list[1].args[2]["versionDescriptor.version"], "commit-2")

    async def test_invalid_selection_and_paths_never_reach_network(self):
        for arguments in (
            {"repository": "unknown"},
            {"repository": "desktop", "path": "/../secret"},
            {"repository": "desktop", "path": "/.env"},
        ):
            with self.subTest(arguments=arguments):
                self.assertIn("error", await self.call(**arguments))
        self.fetch.assert_not_awaited()

    async def test_invalid_configuration_does_not_fall_back(self):
        for raw in ("invalid", "[]", "{}", '{"bad": null}',
                    json.dumps({"desktop": {**REPOSITORIES["desktop"], "organization": "https://evil.example"}})):
            with self.subTest(raw=raw), patch.dict(os.environ, {"SOURCE_REPOSITORIES_JSON": raw}):
                self.assertIn("error", await self.call(repository="desktop"))
        self.fetch.assert_not_awaited()

    async def test_single_repository_is_selected_automatically(self):
        with patch.dict(os.environ, {"SOURCE_REPOSITORIES_JSON": json.dumps({"desktop": REPOSITORIES["desktop"]})}):
            self.fetch.side_effect = [{"isFolder": True}, {"value": []}]
            result = await self.call()
        self.assertEqual(result["repository_alias"], "desktop")

    async def test_legacy_settings_still_work(self):
        with patch.dict(os.environ, {
            "SOURCE_REPOSITORIES_JSON": "", "AZURE_DEVOPS_ORGANIZATION": "legacy-org",
            "AZURE_DEVOPS_PROJECT": "legacy-project", "AZURE_DEVOPS_REPOSITORY": "legacy-repo",
        }):
            self.fetch.side_effect = [{"isFolder": True}, {"value": []}]
            result = await self.call()
        self.assertEqual(result["repository_alias"], "default")
        self.assertIn("/legacy-org/legacy-project/_apis/git/repositories/legacy-repo/items", self.fetch.await_args_list[0].args[1])

    async def test_each_repository_uses_its_own_pat_for_search_requests(self):
        repositories = {
            alias: {**entry, "pat": f"secret-{alias}"}
            for alias, entry in REPOSITORIES.items()
        }
        seen = []

        async def fetch(client, url, params, **kwargs):
            request = httpx.Request("GET", url)
            authorized = next(client.auth.auth_flow(request))
            credentials = base64.b64decode(authorized.headers["Authorization"].split()[1]).decode()
            seen.append((url, credentials))
            if "codesearchresults" in url:
                return {"count": 0, "results": []}
            return {"id": "repo-id", "name": "Repo", "project": {"name": "Project"}}

        self.fetch.side_effect = fetch
        with patch.dict(os.environ, {"SOURCE_REPOSITORIES_JSON": json.dumps(repositories)}):
            for alias in repositories:
                result = await self.call(repository=alias, query="invoice")
                self.assertEqual(result["repository_alias"], alias)
                self.assertNotIn("secret-", json.dumps(result))
        self.assertEqual([credentials for _, credentials in seen], [
            ":secret-desktop", ":secret-desktop", ":secret-billing", ":secret-billing",
        ])

    async def test_pat_values_are_never_returned_in_catalog(self):
        repositories = {"desktop": {**REPOSITORIES["desktop"], "pat": "private-repository-token"}}
        with patch.dict(os.environ, {"SOURCE_REPOSITORIES_JSON": json.dumps(repositories)}):
            result = await self.call(list_repositories=True)
        self.assertNotIn("private-repository-token", json.dumps(result))
        self.assertNotIn("pat", result["repositories"][0])

    async def test_empty_or_missing_pat_uses_shared_credential(self):
        async def fetch(client, url, params, **kwargs):
            request = httpx.Request("GET", url)
            authorized = next(client.auth.auth_flow(request))
            credentials = base64.b64decode(authorized.headers["Authorization"].split()[1]).decode()
            self.assertEqual(credentials, ":test-secret")
            return {"isFolder": True} if "path" in params else {"value": []}

        self.fetch.side_effect = fetch
        for override in ({}, {"pat": ""}, {"pat": "   "}):
            repositories = {"desktop": {**REPOSITORIES["desktop"], **override}}
            with self.subTest(override=override), patch.dict(os.environ, {"SOURCE_REPOSITORIES_JSON": json.dumps(repositories)}):
                result = await self.call(repository="desktop")
                self.assertEqual(result["kind"], "folder")

    async def test_empty_repository_and_default_pats_return_error_without_network(self):
        repositories = {"desktop": {**REPOSITORIES["desktop"], "pat": ""}}
        with patch.dict(os.environ, {"SOURCE_REPOSITORIES_JSON": json.dumps(repositories), "AZURE_DEVOPS_PAT": "  "}):
            result = await self.call(repository="desktop")
        self.assertIn("error", result)
        self.fetch.assert_not_awaited()

    async def test_invalid_pat_is_rejected_without_disclosing_it(self):
        for pat in (123, "private-token\ninvalid"):
            repositories = {"desktop": {**REPOSITORIES["desktop"], "pat": pat}}
            with self.subTest(pat_type=type(pat).__name__), patch.dict(os.environ, {"SOURCE_REPOSITORIES_JSON": json.dumps(repositories)}):
                result = await self.call(repository="desktop")
                self.assertIn("error", result)
                self.assertNotIn("private-token", json.dumps(result))
        self.fetch.assert_not_awaited()
