# FLOOD-RISK PIPELINE OUTPUT STORE
# Azure Blob Storage for the Cloud Optimized GeoTIFF, GeoParquet and STAC catalog.
# Own Azure subscription only. Disposable (teardown tag). Scanned by Gate 2 like
# every other file under infra/.
#
# Access model: no anonymous access and no account keys. Reads use a short-lived
# user delegation SAS signed with an Entra ID identity, and the firewall admits only
# the addresses listed in allowed_ips. A COG is still read by HTTP range request
# that way; it does not need a public container.

terraform {
  required_version = ">= 1.5.0"
  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 4.0"
    }
  }
}

provider "azurerm" {
  features {}
  # Shared keys are disabled on the account, so the provider must use Entra ID for
  # data-plane calls such as creating the container.
  storage_use_azuread = true
}

variable "prefix" {
  type    = string
  default = "floodrisk"
}

variable "location" {
  type    = string
  default = "eastus"
}

variable "allowed_ips" {
  description = "Public IPv4 addresses allowed through the storage firewall (your own, at apply time)."
  type        = list(string)
  default     = []
}

resource "azurerm_resource_group" "flood" {
  name     = "${var.prefix}-rg"
  location = var.location
  tags = {
    purpose  = "flood-risk-pipeline"
    owner    = "luis"
    teardown = "yes"
  }
}

resource "azurerm_storage_account" "outputs" {
  # Accepted risks, each a decision with its reason:
  #checkov:skip=CKV2_AZURE_1:Public FEMA-derived and synthetic outputs only; customer-managed keys need a Key Vault this does not justify
  #checkov:skip=CKV2_AZURE_33:No VNet; access is limited by the IP firewall and user delegation SAS instead of a private endpoint
  #checkov:skip=CKV_AZURE_206:LRS is deliberate for a disposable account; outputs are reproducible from the pipeline
  #checkov:skip=CKV_AZURE_59:Range reads over HTTPS are the point of a COG; the firewall default-denies and only allowed_ips pass
  name                     = "${var.prefix}out01"
  resource_group_name      = azurerm_resource_group.flood.name
  location                 = azurerm_resource_group.flood.location
  account_tier             = "Standard"
  account_replication_type = "LRS"

  # CIS Azure storage public access / NIST SC-28
  allow_nested_items_to_be_public = false
  public_network_access_enabled   = true

  # CIS Azure minimum TLS and secure transfer / NIST SC-8
  min_tls_version            = "TLS1_2"
  https_traffic_only_enabled = true

  # Identity-based access only (NIST IA-2): no account keys, so any SAS must be a
  # user delegation SAS tied to an Entra ID identity.
  shared_access_key_enabled = false

  network_rules {
    default_action = "Deny"
    ip_rules       = var.allowed_ips
    bypass         = ["AzureServices"]
  }

  sas_policy {
    expiration_period = "01.00:00:00"
    expiration_action = "Log"
  }

  blob_properties {
    delete_retention_policy {
      days = 7
    }
    container_delete_retention_policy {
      days = 7
    }
  }

  queue_properties {
    logging {
      delete                = true
      read                  = true
      write                 = true
      version               = "1.0"
      retention_policy_days = 7
    }
  }

  tags = {
    purpose  = "flood-risk-pipeline"
    teardown = "yes"
  }
}

resource "azurerm_storage_container" "outputs" {
  #checkov:skip=CKV2_AZURE_21:Blob read logging needs a Log Analytics workspace this disposable store does not justify
  name                  = "floodrisk"
  storage_account_id    = azurerm_storage_account.outputs.id
  container_access_type = "private"
}

output "storage_account" {
  value = azurerm_storage_account.outputs.name
}

output "container" {
  value = azurerm_storage_container.outputs.name
}
