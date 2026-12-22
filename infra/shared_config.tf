# Local input shared with the Python MCP server. Never commit sharedconf.json.
locals {
  shared_config = jsondecode(file("${path.module}/../sharedconf.json"))

  azure_devops_app_settings = {
    # Repository configuration can contain PATs; redact the entire JSON value.
    SOURCE_REPOSITORIES_JSON = sensitive(try(
      tostring(local.shared_config.SOURCE_REPOSITORIES_JSON),
      jsonencode(local.shared_config.SOURCE_REPOSITORIES_JSON),
      ""
    ))
    AZURE_DEVOPS_ORGANIZATION = tostring(local.shared_config.AZURE_DEVOPS_ORGANIZATION)
    AZURE_DEVOPS_PROJECT      = tostring(local.shared_config.AZURE_DEVOPS_PROJECT)
    AZURE_DEVOPS_REPOSITORY   = tostring(local.shared_config.AZURE_DEVOPS_REPOSITORY)
    # Sensitive hides this value in CLI output; Terraform state still contains it.
    AZURE_DEVOPS_PAT    = sensitive(tostring(local.shared_config.AZURE_DEVOPS_PAT))
    AZURE_DEVOPS_BRANCH = tostring(lookup(local.shared_config, "AZURE_DEVOPS_BRANCH", ""))

    MCP_TENANT_ID = data.azuread_client_config.current.tenant_id
    MCP_API_ID    = azuread_application.mcp_server.client_id
  }
}
