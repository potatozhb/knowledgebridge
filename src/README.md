# Python MCP server and local agent

The server uses standalone `fastmcp` with the MCP SDK. Install the versions in [requirements.txt](requirements.txt) using Python 3.12 or 3.13. App Service is configured for Python 3.12.

| File | Role |
| --- | --- |
| [knowledgebridge/server.py](knowledgebridge/server.py) | Creates the shared FastMCP instance and registers both tool modules |
| [knowledgebridge/tools/demo.py](knowledgebridge/tools/demo.py) | Registers `get_inventory` and `admin_get_order_status` demo tools |
| [knowledgebridge/tools/source_code.py](knowledgebridge/tools/source_code.py) | Registers `explore_source_code` for Azure DevOps |
| [knowledgebridge/middleware/authentication.py](knowledgebridge/middleware/authentication.py) | Creates the JWT verifier and enforces tool permissions |
| [knowledgebridge/config.py](knowledgebridge/config.py) | Loads the local shared configuration without overriding environment variables |
| [knowledgebridge/app.py](knowledgebridge/app.py) | Exposes the MCP HTTP application at `/mcp` |
| [knowledgebridge/client.py](knowledgebridge/client.py) | Lists tools and calls all three directly; prints raw results |
| [knowledgebridge/agent.py](knowledgebridge/agent.py) | Calls a Foundry model and executes requested tools through the MCP client |
| [publish.ps1](publish.ps1) | Packages and submits the server to App Service |

All Python code lives in the `knowledgebridge` package. Tool modules are grouped under `tools/`; configuration is shared in `config.py`, and authentication lives under `middleware/`. Launch modules with `python -m` from this directory. The root `pyproject.toml` also supports `python -m pip install -e .` from the repository root, after which these modules can be launched from any directory. Keep the existing `.venv` and `.env` here.

Run the local regression checks from the repository root:

```powershell
$env:PYTHONPATH = "src"
.\src\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

## Install and run

From `C:\Code\knowledgebridge\src`:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
.\.venv\Scripts\python.exe -m knowledgebridge.client
```

Copy the root `sharedconf.example.json` to `sharedconf.json` and fill it in to enable repository exploration. Inventory and order tools use demonstration data independently of repository access.

Activation is optional when invoking the virtual environment interpreter directly. To activate it in PowerShell:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy RemoteSigned
.\.venv\Scripts\Activate.ps1
```

Run `deactivate` to leave it. After dependency changes, rerun the pip install command with the same interpreter used to start the client or server.

## Local HTTP service

Start this in one terminal:

```powershell
.\.venv\Scripts\python.exe -m uvicorn knowledgebridge.app:app --host 127.0.0.1 --port 8000
```

Use a second terminal to test it:

```powershell
.\.venv\Scripts\python.exe -m knowledgebridge.client --url http://127.0.0.1:8000/mcp
```

Without `--url`, the client uses `MCP_SERVER_URL` from its environment or `.env`. If that is blank, it starts `python -m knowledgebridge.server --transport stdio` automatically using the same Python interpreter. HTTP connections require HTTPS except for loopback addresses. `MCP_AUTH_TOKEN`, when configured, is sent as a bearer token; the remote service must implement matching authentication.

In stdio mode, stdout is reserved for MCP JSON-RPC. Use `logging` or stderr for diagnostics; a plain startup `print()` to stdout causes JSON parsing errors.

## Public and authenticated access

The same `/mcp` endpoint supports anonymous and signed-in callers. `PUBLIC_TOOLS`
in `knowledgebridge/middleware/authentication.py` exposes `get_inventory` to
everyone. A valid Entra token with the configured tenant and a string object ID
adds `explore_source_code` from `USER_TOOLS`. Users whose object IDs appear in
`ADMIN_GROUPS` also receive `admin_get_order_status` from `ADMIN_TOOLS`. Tool
permissions apply both to discovery and direct calls. Stdio callers have
anonymous permissions.

HTTP authentication is optional middleware: missing credentials allow public
access, while supplied invalid or expired credentials return HTTP 401. Tokens
still undergo signature, issuer, audience, and expiration validation. Set
`MCP_TENANT_ID` and `MCP_API_ID` for the server's verifier, including when accepting
anonymous callers.

The local HTTP client signs in by default. To connect anonymously:

```powershell
.\.venv\Scripts\python.exe -m knowledgebridge.client --url http://127.0.0.1:8000/mcp --anonymous
```

Restart the local service after changing permissions. Run `publish.ps1` to deploy
the updated Python service; the existing Foundry OAuth connection can continue
using signed-in access.

## Local AI agent

Set these values in `.env`, using `terraform output -raw foundry_project_endpoint` and the model deployment name configured in Terraform:

```dotenv
PROJECT_ENDPOINT=https://<account>.services.ai.azure.com/api/projects/<project>
MODEL_DEPLOYMENT_NAME=gpt-6.1-sol
MCP_SERVER_URL=
MCP_AUTH_TOKEN=
```

Authenticate with an identity authorized for the project, then run:

```powershell
az login
.\.venv\Scripts\python.exe -m knowledgebridge.agent "Does CRC Desktop support AI auto-billing?"
.\.venv\Scripts\python.exe -m knowledgebridge.agent "Get inventory for KB-100 in SEA" --url http://127.0.0.1:8000/mcp
```

The local agent sends tool schemas to the deployed model, executes requested tools, and feeds results back until an answer is available, up to 16 model rounds. It does not invoke the saved `knowledgebridge-agent` resource. Its instructions are in `agent.py`; the saved agent's instructions are separately defined in `infra/main.tf`. Neither example implements durable conversation memory.

## Repository exploration

`explore_source_code` uses Azure DevOps Code Search and repository file APIs. It does not build a vector index, clone the repository, execute source code, or modify repository files. Code Search must be available and the selected branch indexed. The server needs outbound HTTPS access to `dev.azure.com` and `almsearch.dev.azure.com`.

Configure `SOURCE_REPOSITORIES_JSON` as a readable object in the root
`sharedconf.json` (see `sharedconf.example.json`):

```json
"SOURCE_REPOSITORIES_JSON": {
  "desktop": {
    "description": "Desktop UI and local workflows",
    "organization": "your-organization",
    "project": "your-project",
    "repository": "your-desktop-repository",
    "branch": "main",
    "pat": "<PAT-for-this-repository-organization>"
  },
  "billing": {
    "description": "Billing services and invoice generation",
    "organization": "your-organization",
    "project": "your-project",
    "repository": "your-billing-repository",
    "branch": "main",
    "pat": "<PAT-for-this-repository-organization>"
  }
}
```

The local loader serializes the object to an environment variable. Terraform
does the same for App Service; no escaped JSON string is needed in the file.
An empty or omitted branch uses the repository's default branch. Each repository
can specify its own `pat` with Code Read scope and repository access in that
organization. An omitted, empty, or whitespace-only `pat` falls back to
`AZURE_DEVOPS_PAT`. If both are empty, the tool returns an error. PATs stay server-side and
are excluded from repository discovery responses. Terraform marks the repository
JSON sensitive, but its state and saved plans still contain the credentials.
Keep `sharedconf.json`, state, and plans out of Git. Existing tool authorization applies to the whole
catalog: users allowed to call `explore_source_code` can explore every configured
repository. Repository-specific user permissions are not implemented.

Use `{"list_repositories": true}` to discover aliases and descriptions, then
`{"repository": "desktop", "query": "AutoBilling"}` to search. Reuse the alias
for file reads, for example `{"repository": "desktop", "path": "/src/App.cs"}`.
Search several repositories with separate calls. When multiple repositories are
configured, an omitted alias returns the catalog without searching; a single
repository is selected automatically. Successful search, folder, and file
responses include `repository_alias`. Invalid configuration or unknown aliases
return errors before contacting Azure DevOps. When the setting is absent or
blank, the original `AZURE_DEVOPS_*` repository settings remain supported.

The demo client searches each configured repository sequentially by default and
calls only tools exposed to the current user. To search one repository, run from
`src` (replace `desktop` with a configured alias):

```powershell
.\.venv\Scripts\python.exe -m knowledgebridge.client --url http://127.0.0.1:8000/mcp --repository desktop --query AutoBilling
```

VS Code launch configurations set `PYDEVD_USE_SYS_MONITORING=0` to avoid the
Python 3.13/debugpy dummy-thread shutdown issue. This changes debugger tracing
only; restart the debugger session after changing the setting.

After editing the shared configuration, restart the local process. For Azure,
review/apply Terraform to update App Service settings. Publish Python changes
separately using `publish.ps1`.

| Arguments | Behavior |
| --- | --- |
| `{"query": "AutoBilling", "max_results": 3}` | Search the configured repository; a nonempty query takes priority over path |
| `{"path": "/"}` | List the root folder |
| `{"path": "/src/Program.cs", "start_line": 1, "max_lines": 100}` | Read a bounded file section; replace the path with an actual result |

Search results include matched file evidence and pagination metadata. Use `next_offset` as the next request's `offset`; offsets above 1000 require narrowing the query. Search page size is capped at 5 and file reads at 200 lines. Folder listings are bounded. Errors or incomplete indexing mean insufficient evidence, not proof a feature is absent.

The tool returns structured dictionaries for search, folder, file, or error results. Source details are provided to the model for verification. Both agent instruction sets require a business answer starting with Supported, Partially supported, Not supported, or Insufficient evidence, and prohibit source code and source references in the answer. This is an instruction policy; enforce access permissions at the service boundary as well. The direct client deliberately prints raw tool output.

## Publish to App Service

Create or update the infrastructure using [infra/README.md](../infra/README.md), then from this directory run:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\publish.ps1
```

To override the current deployment defaults:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\publish.ps1 -AppName "<app-name>" -ResourceGroup "<existing-group>" -SubscriptionId "<subscription-id>"
```

Use `-PackageOnly` to create `app.zip` without contacting Azure. The ZIP includes `requirements.txt` and the Python server modules under `knowledgebridge/`; it excludes the local client, agent, configuration files, and virtual environment.

The App Service startup command is:

```text
python -m uvicorn knowledgebridge.app:app --host 0.0.0.0 --port 8000
```

The remote URL is `https://<app-default-domain>/mcp`. Replace the local URL with this address in Foundry's `agent_mcp_url` or the client's `--url`/`MCP_SERVER_URL`. The hosted process runs independently of your computer. `client.py` is not required on App Service.

Publishing submits an asynchronous build; submission does not confirm build success. The script prints a deployment status command. Check deployment history before repeating an upload after a CLI 502. Use App Service Log stream or `az webapp log tail` for runtime output; Python `logger.info(...)` messages are server diagnostics.

| Change | Required update |
| --- | --- |
| Hosted Python tool implementation or requirements | Run `publish.ps1` |
| Shared Azure DevOps settings | Review and apply Terraform to update App Service environment variables |
| Saved agent instructions, approval policy, or model capacity | Review and apply Terraform; no Python publication required |
| Local agent instructions or `.env` | Restart the local agent |

Current saved-agent approval configuration automatically approves all three tools. To require confirmation for one tool, move its name from `never.tool_names` to `always.tool_names` under `require_approval` in `infra/main.tf`, apply Terraform, and use the updated agent version in a fresh playground conversation.
