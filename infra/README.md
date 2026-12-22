# Terraform infrastructure

Terraform reads an existing resource group and manages the Foundry and App Service resources inside it. It does not create the resource group or publish Python code.

| Resource | Current configuration |
| --- | --- |
| Foundry account | AIServices, S0, system-assigned identity; Entra authentication |
| Foundry project | `knowledge-bridge`, system-assigned identity |
| User access | Project-scoped Foundry User assignments for `foundry_user_object_ids` |
| Model deployment | `gpt-6.1-sol`, version `2026-09-29`, GlobalStandard, capacity 500 |
| Saved agent | `knowledgebridge-agent`, referencing the managed model deployment |
| MCP host | Linux App Service, Python 3.12, B1 plan, one worker, always on |
| App settings | Shared Azure DevOps configuration and remote dependency build enabled |

These are desired settings in the files, not a live deployment status report. Capacity changes require a successful apply and sufficient regional subscription quota. For this model, capacity 500 is configured as 500,000 tokens/minute; it does not guarantee requests will avoid rate limits.

The account name defaults to `knowledge-bridge-foundry-<subscription-hash>-v1`. The App Service name defaults to `knowledge-bridge-tools-<subscription-hash>`. Both can be overridden. Region follows the existing resource group's location.

Search, Storage, SQL, queues, private endpoints, Teams integration, and the PDF pipeline are not provisioned here. Public network access is enabled for Foundry. The Python application verifies MCP bearer tokens and applies its tool permission map.

## Configure

Requirements: Terraform 1.7 or later below 2.0, Azure CLI, and an identity permitted to create the resources and assign project roles. Provider constraints and selected versions are defined by `main.tf` and `.terraform.lock.hcl`.

1. Manually create or select the resource group in the intended subscription.
2. From the repository root, copy `sharedconf.example.json` to `sharedconf.json` and fill in Azure DevOps values. Terraform reads this file through `shared_config.tf`.
3. From `infra`, copy `terraform.tfvars.example` to `terraform.tfvars` if starting a fresh checkout. Do not overwrite an existing configuration.
4. Set `subscription_id`, `resource_group_name`, `agent_model_deployment`, `agent_mcp_url`, and authorized user object IDs for your deployment.

For multiple source repositories, edit the `SOURCE_REPOSITORIES_JSON` object in
the root `sharedconf.json`; its aliases, descriptions, organization, project,
repository, and optional branch are documented in [the source README](../src/README.md#repository-exploration).
Terraform serializes this object into the App Service environment variable with
the same name. Review/apply a new plan after configuration changes; republish
Python only when its implementation changes. Each repository can include a
`pat`; omitting it or leaving it blank uses the shared `AZURE_DEVOPS_PAT`. The repository JSON app
setting is sensitive because it can contain credentials, which still remain in
Terraform state and saved plans. Repositories share the existing
`explore_source_code` permission.

Example values, with placeholders to replace:

```hcl
subscription_id        = "<subscription-id>"
resource_group_name    = "knowledge-bridge"
agent_model_deployment = "gpt-6.1-sol"
agent_mcp_url          = "https://<app-default-domain>/mcp"
foundry_user_object_ids = ["<user-object-id-in-this-tenant>"]
```

Find your user object ID in Microsoft Entra ID > Users > your user > Overview > Object ID, or run:

```powershell
az login
az account set --subscription "<subscription-id>"
az ad signed-in-user show --query id -o tsv
```

Use the ID from the subscription's tenant. Guest users can have different object IDs in different tenants. The current role resource expects users, not groups or service principals. Azure resource ownership alone does not necessarily grant Foundry agent data-plane permissions.

The shared PAT requires Code: Read and permission to read the selected repository. It becomes an App Service environment variable. Terraform sensitivity redacts normal output but does not remove the PAT from state or saved plan files. Keep these files protected and out of Git. Configure suitable inbound access control for the hosted MCP server before supplying repository credentials.

## Plan and apply

From `C:\Code\knowledgebridge\infra`:

```powershell
terraform init
terraform workspace show
terraform plan -out=changes.tfplan
terraform apply changes.tfplan
terraform output -raw foundry_project_endpoint
terraform output -raw app_service_url
```

Review the plan before applying, especially replacements and deletions. If using the local subscription override file, include it when planning:

```powershell
terraform plan '-var-file=subscription-config.tfvars' -out=changes.tfplan
terraform apply changes.tfplan
```

`terraform.tfvars` loads automatically; a file named `subscription-config.tfvars` does not. Explicit var-file values override automatic values. Azure CLI subscription selection does not override Terraform's `subscription_id`. Check the selected workspace, state resource IDs, and variables before changing subscriptions; use separate state for independent deployments. Historical workspace names alone do not prove which subscription their state contains.

The current code defaults to subscription `d91e42dc-66e4-4fe3-b7c7-6514252fa9d5` and resource group `knowledge-bridge`. The defaults resolve to account `knowledge-bridge-foundry-2450df37-v1` and App Service `knowledge-bridge-tools-2450`. Overrides can change these values; use outputs for the actual deployment.

Run `terraform init` for an uninitialized directory or inconsistent provider lock selection. Ordinary variable, model capacity, or agent instruction edits need a new plan/apply, not reinitialization. Upgrade provider versions only deliberately.

## MCP app registrations and Foundry OAuth

`authentication.tf` creates two single-tenant Entra app registrations and their service principals:

- `knowledgebridge-mcp-server` exposes the delegated `access_as_user` scope at `api://<mcp_api_id>` and issues v2 access tokens for the Python JWT verifier.
- `knowledgebridge-mcp-client` requests that permission. Foundry uses its Web callbacks and client secret; the local MSAL public client uses `http://localhost` without a secret.

The deploying identity needs permission to register applications in the subscription's tenant, in addition to its Azure resource permissions. User consent is requested during login; tenant policy might require an administrator to grant consent. Terraform does not grant tenant-wide admin consent.

Terraform also creates the `knowledgebridge-mcp-oauth` project connection with OAuth Identity Passthrough and attaches it to the saved agent through `project_connection_id`. The connection uses the managed client ID and secret, tenant OAuth endpoints, and `access_as_user offline_access` scopes. Its target is `agent_mcp_url`; keep that set to the hosted `/mcp` endpoint.

After reviewing and applying the plan, inspect the connection name and OAuth settings:

```powershell
terraform output foundry_mcp_oauth
terraform output mcp_connection_name
```

There is no need to enter the secret in the portal. Terraform stores it in state and saved plans; keep them protected. To rotate it, plan with `-replace=azuread_application_password.mcp_client`, then review/apply; Terraform updates the connection too. `terraform output -raw mcp_client_secret` remains available for manual configuration of a separate connection.

Terraform reads the connection's generated `redirectUrl` and registers it under the client app's **Web** platform before updating the agent. Optional callbacks for additional connections can be supplied in `terraform.tfvars`:

```hcl
foundry_oauth_redirect_uris = ["https://<additional-exact-callback-url-from-foundry>"]
```

Leave this list empty when using only the managed connection. Avoid editing callbacks only in the portal: a subsequent apply restores the managed callback and this list.

App Service automatically receives `MCP_TENANT_ID` and `MCP_API_ID` from the managed registrations; those keys in `sharedconf.json` no longer control the hosted identity. Applying this change switches the hosted API audience and configures the saved agent's OAuth connection; update local configuration to match. Existing app registrations and manually created connections are not imported or deleted by this change.

For local use, update the existing identity settings in `sharedconf.json` with the outputs below. Explicit environment variables take precedence; the client loads shared configuration before `src/.env`, so `.env` does not override keys already supplied by shared configuration. Do not add the Foundry secret to the Python public client.

```powershell
terraform output -raw mcp_tenant_id   # MCP_TENANT_ID
terraform output -raw mcp_api_id      # MCP_API_ID
terraform output -raw mcp_client_id   # MCP_CLIENT_ID
```

Verify by selecting the updated saved agent version in Foundry, starting a new conversation, completing OAuth sign-in, and requesting inventory for `KB-100` in `SEA`. Expect a successful tool response after consent. The authenticated user's object ID must also be allowed in `TOOL_PERMISSIONS` in `src/knowledgebridge/middleware/authentication.py`; successful authentication alone does not grant tool access. Each user completes their own OAuth consent flow; the client secret does not authorize the agent to bypass user permissions.

## Model and saved agent

`azurerm_cognitive_deployment.agent_model` deploys the model to the Foundry account. `agent_model_deployment` controls its deployment name; the model catalog name and version are defined in the resource's `model` block. The saved agent references the deployment resource, so Terraform orders model creation before agent creation.

Model capacity is set in the resource's `sku.capacity`. A token rate limit error concerns this deployment's quota, not App Service instance count. Multi-round repository exploration repeatedly sends growing context, so a small number of user questions can consume many model tokens. Review available quota before increasing capacity, reduce unnecessary context/tool rounds where appropriate, and respect retry delays. Publishing Python does not change model quota.

The agent uses `Microsoft.Foundry/agents@v1`. Its `parent_id` is the project data-plane hostname and path without `https://`; it is not an Azure Resource Manager ID. The body includes `name` and `definition`.

The MCP configuration is in `azapi_data_plane_resource.knowledgebridge_agent.body.definition.tools`:

- `server_label` is `KnowledgeBridge_MCP_Tools` and must satisfy the API's identifier pattern.
- `server_url` comes from `agent_mcp_url` and must be reachable by Foundry.
- `project_connection_id` references the managed `knowledgebridge-mcp-oauth` OAuth connection.
- All three tools are allowlisted.
- `require_approval.never.tool_names` currently includes all three; `always.tool_names` is empty.

To require approval for `explore_source_code`, move it to the `always` list and remove it from `never`, then review/apply Terraform. Select the updated agent version in a fresh Foundry conversation. Instructions prohibit exposing source code, filenames, paths, and line references in business answers. The separate local `src/knowledgebridge/agent.py` has its own instructions and directly executes allowed tool calls.

## Publish and verify the MCP server

Terraform creates the host; publish the server using [the Python instructions](../src/README.md). The script uploads requirements and the `knowledgebridge/` server package, sets the Uvicorn startup command, and submits an asynchronous remote build. It does not upload `sharedconf.json` or the local AI client.

For the current defaults:

```powershell
az webapp log deployment list -n knowledge-bridge-tools-2450 -g knowledge-bridge --query "[0].{status:status,complete:complete,progress:progress}" -o json
az webapp log tail -n knowledge-bridge-tools-2450 -g knowledge-bridge
```

Select the correct Azure CLI subscription first. Deployment status 4 means build/deployment success; status 3 means failure. A successful deployment can still have a runtime startup problem: inspect Log stream and test the MCP protocol with `python -m knowledgebridge.client --url https://<app-default-domain>/mcp`. A browser GET alone does not perform MCP initialization.

## Common recovery checks

| Error | Check and next step |
| --- | --- |
| Resource group not found | Verify Terraform subscription, group name, and var-file. The group must already exist. |
| `PrincipalNotFound` | Resolve the user object ID in the subscription tenant; check assignment type and directory replication. |
| Agent API 403 | Ensure the applying identity has the required Foundry project data-plane role; allow role propagation. |
| `Project not found` | Compare the actual project endpoint, subscription, account, and project name. ARM success alone does not prove the data-plane route is ready. Persisting failures may need Azure support. |
| `FlagMustBeSetForRestore` | The account name is held by a soft-deleted resource. Choose recovery or permanent purge deliberately; removing Terraform state does not purge Azure resources. |
| Resource already exists | Import the matching live resource into the correct state instead of creating a duplicate. |
| Model deployment 404 | Confirm the deployment exists in this account and its deployment name matches the agent setting. |
| Model 429 | Check deployment token/request limits and regional subscription quota; review `sku.capacity` and retry delays. |
| App Service quota failure | Check the selected plan SKU and region's subscription quota before changing capacity or location. |
| ZIP deploy CLI 502 | Inspect deployment history first; the server may have accepted the upload. Inspect build logs before retrying. |

`terraform plan -refresh-only` reviews drift for resources already tracked in state; it does not discover and import missing resources. `terraform state rm` forgets a resource without deleting it in Azure, and a subsequent normal plan may try to create it again. Preserve a protected state backup before state repairs.
