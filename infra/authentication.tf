variable "foundry_oauth_redirect_uris" {
  description = "Additional HTTPS Web callbacks, alongside the callback automatically supplied by the managed Foundry connection."
  type        = set(string)
  default     = []

  validation {
    condition     = alltrue([for uri in var.foundry_oauth_redirect_uris : startswith(uri, "https://")])
    error_message = "Foundry Web callback URLs must use HTTPS."
  }
}

data "azuread_client_config" "current" {}

locals {
  # Stable scope identifier across plans; unique to this tenant and deployment.
  mcp_access_scope_id = uuidv5("url", "https://knowledgebridge/${data.azuread_client_config.current.tenant_id}/${var.subscription_id}/access_as_user")
}

resource "azuread_application" "mcp_server" {
  display_name     = "knowledgebridge-mcp-server"
  sign_in_audience = "AzureADMyOrg"
  owners           = [data.azuread_client_config.current.object_id]

  api {
    # The Python verifier expects a v2 issuer and the API client ID as audience.
    requested_access_token_version = 2

    oauth2_permission_scope {
      id                         = local.mcp_access_scope_id
      value                      = "access_as_user"
      type                       = "User"
      enabled                    = true
      admin_consent_display_name = "Access KnowledgeBridge as a user"
      admin_consent_description  = "Allow the application to access KnowledgeBridge tools on behalf of the signed-in user."
      user_consent_display_name  = "Access KnowledgeBridge as you"
      user_consent_description   = "Allow the application to access your permitted KnowledgeBridge tools."
    }
  }

  # Managed separately because the URI depends on this application's generated ID.
  lifecycle {
    ignore_changes = [identifier_uris]
  }
}

resource "azuread_application_identifier_uri" "mcp_server" {
  application_id = azuread_application.mcp_server.id
  identifier_uri = "api://${azuread_application.mcp_server.client_id}"
}

resource "azuread_service_principal" "mcp_server" {
  client_id = azuread_application.mcp_server.client_id
  owners    = [data.azuread_client_config.current.object_id]
}

resource "azuread_application" "mcp_client" {
  display_name                   = "knowledgebridge-mcp-client"
  sign_in_audience               = "AzureADMyOrg"
  owners                         = [data.azuread_client_config.current.object_id]
  fallback_public_client_enabled = false

  # The connection generates its callback after this application exists.
  # Manage Web callbacks separately below to avoid a dependency cycle.
  lifecycle {
    ignore_changes = [web]
  }

  # Local MSAL interactive login uses loopback without a secret. Foundry uses
  # only the HTTPS Web callbacks above, with the client secret below.
  public_client {
    redirect_uris = ["http://localhost"]
  }

  required_resource_access {
    resource_app_id = azuread_application.mcp_server.client_id
    resource_access {
      id   = local.mcp_access_scope_id
      type = "Scope"
    }
  }
}

resource "azuread_service_principal" "mcp_client" {
  client_id = azuread_application.mcp_client.client_id
  owners    = [data.azuread_client_config.current.object_id]
}

resource "azuread_application_password" "mcp_client" {
  application_id = azuread_application.mcp_client.id
  display_name   = "Foundry OAuth"
}

resource "azapi_resource" "mcp_connection" {
  type      = "Microsoft.CognitiveServices/accounts/projects/connections@2026-05-01"
  parent_id = azurerm_cognitive_account_project.main.id
  name      = "knowledgebridge-mcp-oauth"

  # RemoteTool OAuth fields are supported by the service but missing from
  # the generic Cognitive Services connection schema bundled with AzAPI.
  schema_validation_enabled = false
  body = {
    properties = {
      category         = "RemoteTool"
      authType         = "OAuth2"
      target           = var.agent_mcp_url
      authorizationUrl = "https://login.microsoftonline.com/${data.azuread_client_config.current.tenant_id}/oauth2/v2.0/authorize"
      tokenUrl         = "https://login.microsoftonline.com/${data.azuread_client_config.current.tenant_id}/oauth2/v2.0/token"
      refreshUrl       = "https://login.microsoftonline.com/${data.azuread_client_config.current.tenant_id}/oauth2/v2.0/token"
      scopes           = ["${azuread_application_identifier_uri.mcp_server.identifier_uri}/access_as_user", "offline_access"]
      credentials = {
        clientId     = azuread_application.mcp_client.client_id
        clientSecret = azuread_application_password.mcp_client.value
      }
    }
  }

  response_export_values = ["properties.redirectUrl"]
}

resource "azuread_application_redirect_uris" "foundry" {
  application_id = azuread_application.mcp_client.id
  type           = "Web"
  redirect_uris = setunion(
    var.foundry_oauth_redirect_uris,
    toset([azapi_resource.mcp_connection.output.properties.redirectUrl])
  )
}

output "mcp_connection_name" {
  description = "OAuth project connection referenced by the saved agent's MCP tool."
  value       = azapi_resource.mcp_connection.name
}

output "mcp_tenant_id" {
  value = data.azuread_client_config.current.tenant_id
}

output "mcp_api_id" {
  value = azuread_application.mcp_server.client_id
}

output "mcp_client_id" {
  value = azuread_application.mcp_client.client_id
}

output "mcp_client_secret" {
  description = "Foundry client secret value. Stored in Terraform state; do not place it in the local public client configuration."
  value       = azuread_application_password.mcp_client.value
  sensitive   = true
}

output "foundry_mcp_oauth" {
  description = "Fields for Foundry's OAuth Identity Passthrough form; retrieve the secret separately."
  value = {
    endpoint    = "https://${azurerm_linux_web_app.tools.default_hostname}/mcp"
    client_id   = azuread_application.mcp_client.client_id
    auth_url    = "https://login.microsoftonline.com/${data.azuread_client_config.current.tenant_id}/oauth2/v2.0/authorize"
    token_url   = "https://login.microsoftonline.com/${data.azuread_client_config.current.tenant_id}/oauth2/v2.0/token"
    refresh_url = "https://login.microsoftonline.com/${data.azuread_client_config.current.tenant_id}/oauth2/v2.0/token"
    scopes      = "${azuread_application_identifier_uri.mcp_server.identifier_uri}/access_as_user offline_access"
  }
}
