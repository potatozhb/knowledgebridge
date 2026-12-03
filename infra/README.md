# KnowledgeBridge Foundry infrastructure

`main.tf` looks up the manually created `knowledge-bridge` resource group and uses its location (currently Canada Central) to add a Microsoft Foundry account (`AIServices`, S0) with a `knowledge-bridge` project. The account and project use system-assigned identities. API-key authentication is disabled; development access uses a public endpoint with Entra authentication. Private networking remains a later infrastructure phase.

The default account/subdomain name includes a stable subscription hash. Override `foundry_account_name` if the name is already taken. Set `resource_group_name` to use a different existing group. Terraform does not create or manage the resource group. A `removed` block with `destroy = false` safely releases the previously tracked group from state on apply while preserving it in Azure; this requires Terraform 1.7 or later. Do not import the group.

From `infra/`:

```powershell
az login
az account set --subscription "NEW-SUBSCRIPTION-ID"
check the user id: az ad signed-in-user show --query id --output tsv
terraform init
terraform fmt -check
terraform validate
terraform plan -out="foundry.tfplan"
# Review the plan: only Foundry resources may be created; the group is read and safely forgotten if previously tracked.
terraform apply foundry.tfplan
terraform output -raw foundry_project_endpoint
```

Terraform outputs the account ID, project ID, and project endpoint. Keep state and saved plans private. Previously saved plans predate the switch to an existing-group lookup. Generate a fresh plan before applying; do not apply an old plan.

No model deployment or MCP hosting is included. Before creating the agent, deploy a compatible model in this Foundry account and grant the setup identity Foundry User (previously Azure AI User) access to the project. Configuring an authenticated MCP connection also requires the relevant project connection permissions. Resource-management Contributor access alone does not imply agent data-plane access.

## Run the simple Python example

See [src/README.md](../src/README.md). The local agent uses the Foundry model configured in `src/.env` and calls the two tools through MCP.

From the repository root:

```powershell
src/.venv/Scripts/python.exe -m pip install -r src/requirements.txt
src/.venv/Scripts/python.exe src/localagent.py "What is the status of SO-1002?"
```

## Verification (2026-11-24)

Terraform formatting and validation passed with AzureRM 4.81.0. The current authenticated plan saved as `foundry.tfplan` reads the existing group and reports 2 to add, 0 to change, 0 to destroy; only the Foundry account and project are created. No apply was run. The local MCP client and Foundry model example were verified. The existing MCP smoke test passed discovery, both tool calls, missing records, and malformed inputs. Live agent creation and Foundry-to-MCP calls await a model deployment and hosted HTTPS MCP URL.

## Recover a soft-deleted Foundry account

Azure retains soft-deleted accounts and reserves their names. If apply returns `FlagMustBeSetForRestore`, recover the existing account and import it into Terraform rather than purging it. For the default KnowledgeBridge account, run from the repository root:

```powershell
az cognitiveservices account recover --name knowledge-bridge-foundry-46535bec --resource-group knowledge-bridge --location canadacentral --subscription 2f482561-182f-4bd5-840b-1dc7d21f0811
terraform -chdir=infra import azurerm_cognitive_account.foundry /subscriptions/2f482561-182f-4bd5-840b-1dc7d21f0811/resourceGroups/knowledge-bridge/providers/Microsoft.CognitiveServices/accounts/knowledge-bridge-foundry-46535bec
terraform -chdir=infra plan -out="foundry.tfplan"
terraform -chdir=infra apply foundry.tfplan
```

Import only if the account is not already in state (`terraform -chdir=infra state list`). Use the actual account name and region if overridden. After recovery, generate a fresh plan; previously saved create plans are obsolete. The resource group remains externally managed.

References: [Azure CLI account recovery](https://learn.microsoft.com/cli/azure/cognitiveservices/account#az-cognitiveservices-account-recover), [Terraform account import](https://registry.terraform.io/providers/hashicorp/azurerm/latest/docs/resources/cognitive_account).

## Agent builder access

Set `foundry_user_object_ids` to the Entra object IDs of users who need to build or use agents. Terraform assigns Foundry User at this project only. The local ignored `terraform.tfvars` includes the current developer; use `terraform.tfvars.example` as a template for other environments. Use the user object ID from the subscription tenant, especially for guest accounts.

```powershell
az ad signed-in-user show --query id -o tsv
terraform -chdir=infra plan -out="foundry-access.tfplan"
terraform -chdir=infra apply foundry-access.tfplan
```

Owner or Contributor resource-management access does not replace Foundry agent data-plane access. Applying role assignments requires role-assignment permissions. After assignment, allow Azure RBAC propagation and refresh the Foundry portal; sign out and in again if the existing session remains stale.

[Foundry RBAC documentation](https://learn.microsoft.com/en-us/azure/foundry/concepts/rbac-foundry).

## Python MCP App Service

`app_service.tf` creates a Linux B1 App Service plan and Python 3.12 Web App in the existing resource group. HTTPS and TLS 1.2 are enforced, Always On is enabled, and FTP/basic publishing authentication is disabled. A system-assigned managed identity is available for future SQL, Storage, or other service permissions; no downstream access is granted by this configuration.

The default app name is `knowledge-bridge-tools-46535bec`; override `app_service_name` if necessary. Estimated B1 Linux plan cost in Canada Central is approximately US$13/month for one instance, excluding other Azure services and data transfer. A paid plan continues billing while allocated, even before application code is deployed.

From the repository root:

```powershell
terraform -chdir=infra init
terraform -chdir=infra validate
terraform -chdir=infra plan -out="app-service.tfplan"
terraform -chdir=infra apply app-service.tfplan
terraform -chdir=infra output -raw app_service_url
```

This provisions hosting only. The Python MCP server still needs to be deployed with an HTTP entrypoint, startup configuration, and endpoint authentication before connecting a Foundry agent. The initial Web App URL is not yet an MCP endpoint. Local `src/.env` and agent/client files are not uploaded during resource creation.

App Service provisioning completed successfully: 2 resources added, 0 changed, 0 destroyed. Azure reports the Web App as Running with HTTPS enabled. The existing resource group and Foundry resources were unchanged.

- Web App: `knowledge-bridge-tools-46535bec`
- App Service plan: `knowledge-bridge-tools-plan` (Linux B1, one instance)
- URL: https://knowledge-bridge-tools-46535bec.azurewebsites.net
- [Open the Web App in Azure Portal](https://portal.azure.com/#resource/subscriptions/2f482561-182f-4bd5-840b-1dc7d21f0811/resourceGroups/knowledge-bridge/providers/Microsoft.Web/sites/knowledge-bridge-tools-46535bec/overview)

MCP application code has not been deployed to this Web App yet.

## Subscription-specific Terraform state

The Visual Studio Professional subscription (`69feff3c-2c0a-4c0f-b633-367ff3ca483d`) uses the workspace `subscription-69feff3c`.
Its local, git-ignored variable overrides are in `subscription-69feff3c.tfvars`, including the user object ID for that tenant.

```powershell
cd C:\Code\knowledgebridge\infra
terraform workspace select subscription-69feff3c
terraform plan -var-file="subscription-69feff3c.tfvars" -out="subscription-69feff3c.tfplan"
terraform apply "subscription-69feff3c.tfplan"
```

The `default` workspace retains state for the original AMPM subscription (`2f482561-182f-4bd5-840b-1dc7d21f0811`). Switching workspaces does not switch variable defaults; always use subscription-specific variables and inspect the target subscription before applying. Do not apply the new-subscription configuration against the old workspace.