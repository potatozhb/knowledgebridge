# Local input shared with the Python MCP server. Never commit sharedconf.json.
locals {
  shared_config = jsondecode(file("${path.module}/../sharedconf.json"))

  azure_devops_app_settings = {
    AZURE_DEVOPS_ORGANIZATION = tostring(local.shared_config.AZURE_DEVOPS_ORGANIZATION)
    AZURE_DEVOPS_PROJECT      = tostring(local.shared_config.AZURE_DEVOPS_PROJECT)
    AZURE_DEVOPS_REPOSITORY   = tostring(local.shared_config.AZURE_DEVOPS_REPOSITORY)
    # Sensitive hides this value in CLI output; Terraform state still contains it.
    AZURE_DEVOPS_PAT    = sensitive(tostring(local.shared_config.AZURE_DEVOPS_PAT))
    AZURE_DEVOPS_BRANCH = tostring(lookup(local.shared_config, "AZURE_DEVOPS_BRANCH", ""))

    MCP_TENANT_ID       = tostring(local.shared_config.MCP_TENANT_ID)
    MCP_API_CLIENT_ID   = tostring(local.shared_config.MCP_API_CLIENT_ID)
  }
}
