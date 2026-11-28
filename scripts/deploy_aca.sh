#!/usr/bin/env bash
set -euo pipefail

: "${RESOURCE_GROUP:?Set RESOURCE_GROUP.}"
: "${IMAGE:?Set IMAGE to the GHCR image reference.}"
: "${GHCR_USERNAME:?Set GHCR_USERNAME.}"
: "${AZURE_OPENAI_ENDPOINT:?Set AZURE_OPENAI_ENDPOINT.}"
: "${AZURE_OPENAI_ACCOUNT_NAME:?Set AZURE_OPENAI_ACCOUNT_NAME.}"

NAME_PREFIX="${NAME_PREFIX:-trip-planner}"
LOCATION="${LOCATION:-eastus2}"
AZURE_OPENAI_RESOURCE_GROUP="${AZURE_OPENAI_RESOURCE_GROUP:-$RESOURCE_GROUP}"
AZURE_OPENAI_DEPLOYMENT="${AZURE_OPENAI_DEPLOYMENT:-gpt-6-luna}"
AZURE_OPENAI_API_VERSION="${AZURE_OPENAI_API_VERSION:-preview}"
ASSIGN_OPENAI_ROLE="${ASSIGN_OPENAI_ROLE:-true}"
ALLOWED_IP_RANGES="${ALLOWED_IP_RANGES:-[]}"
CAPTURE_SENSITIVE_TELEMETRY="${CAPTURE_SENSITIVE_TELEMETRY:-true}"
OTLP_ENDPOINT="${OTLP_ENDPOINT:-}"
REGISTER_PROVIDERS="${REGISTER_PROVIDERS:-1}"

command -v az >/dev/null || { echo "Azure CLI is required."; exit 1; }
command -v jq >/dev/null || { echo "jq is required."; exit 1; }

if [[ -z "${GHCR_PAT:-}" ]]; then
  read -rsp "GHCR PAT (read:packages): " GHCR_PAT
  echo
fi

az account show --output none

if [[ "$REGISTER_PROVIDERS" == "1" ]]; then
  for namespace in Microsoft.App Microsoft.OperationalInsights Microsoft.CognitiveServices; do
    az provider register --namespace "$namespace" --wait --output none
  done
fi

az group create --name "$RESOURCE_GROUP" --location "$LOCATION" --output none

PARAMS_FILE="$(mktemp)"
trap 'rm -f "$PARAMS_FILE"' EXIT

jq -n \
  --arg namePrefix "$NAME_PREFIX" \
  --arg location "$LOCATION" \
  --arg image "$IMAGE" \
  --arg ghcrUsername "$GHCR_USERNAME" \
  --arg ghcrPat "$GHCR_PAT" \
  --arg azureOpenAIEndpoint "$AZURE_OPENAI_ENDPOINT" \
  --arg azureOpenAIAccountName "$AZURE_OPENAI_ACCOUNT_NAME" \
  --arg azureOpenAIResourceGroup "$AZURE_OPENAI_RESOURCE_GROUP" \
  --arg azureOpenAIDeployment "$AZURE_OPENAI_DEPLOYMENT" \
  --arg azureOpenAIApiVersion "$AZURE_OPENAI_API_VERSION" \
  --arg otlpEndpoint "$OTLP_ENDPOINT" \
  --argjson assignOpenAIRole "$ASSIGN_OPENAI_ROLE" \
  --argjson allowedIpRanges "$ALLOWED_IP_RANGES" \
  --argjson captureSensitiveTelemetry "$CAPTURE_SENSITIVE_TELEMETRY" \
  '{
    "$schema": "https://schema.management.azure.com/schemas/2019-04-01/deploymentParameters.json#",
    "contentVersion": "1.0.0.0",
    "parameters": {
      "namePrefix": { "value": $namePrefix },
      "location": { "value": $location },
      "image": { "value": $image },
      "ghcrUsername": { "value": $ghcrUsername },
      "ghcrPat": { "value": $ghcrPat },
      "azureOpenAIEndpoint": { "value": $azureOpenAIEndpoint },
      "azureOpenAIAccountName": { "value": $azureOpenAIAccountName },
      "azureOpenAIResourceGroup": { "value": $azureOpenAIResourceGroup },
      "azureOpenAIDeployment": { "value": $azureOpenAIDeployment },
      "azureOpenAIApiVersion": { "value": $azureOpenAIApiVersion },
      "otlpEndpoint": { "value": $otlpEndpoint },
      "assignOpenAIRole": { "value": $assignOpenAIRole },
      "allowedIpRanges": { "value": $allowedIpRanges },
      "captureSensitiveTelemetry": { "value": $captureSensitiveTelemetry }
    }
  }' > "$PARAMS_FILE"

DEPLOYMENT_NAME="${NAME_PREFIX}-$(date +%Y%m%d%H%M%S)"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

az deployment group create \
  --resource-group "$RESOURCE_GROUP" \
  --name "$DEPLOYMENT_NAME" \
  --template-file "$SCRIPT_DIR/../infra/main.bicep" \
  --parameters "@$PARAMS_FILE" \
  --output none

FQDN="$(az deployment group show \
  --resource-group "$RESOURCE_GROUP" \
  --name "$DEPLOYMENT_NAME" \
  --query properties.outputs.fqdn.value \
  --output tsv)"

APP_INSIGHTS_NAME="$(az deployment group show \
  --resource-group "$RESOURCE_GROUP" \
  --name "$DEPLOYMENT_NAME" \
  --query properties.outputs.applicationInsightsName.value \
  --output tsv)"

printf 'Deployed: https://%s\n' "$FQDN"
printf 'Application Insights: %s\n' "$APP_INSIGHTS_NAME"
printf 'Logs: az containerapp logs show --resource-group %s --name %s-app --follow\n' \
  "$RESOURCE_GROUP" "$NAME_PREFIX"
