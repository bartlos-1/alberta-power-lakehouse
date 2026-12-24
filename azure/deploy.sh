#!/usr/bin/env bash
# Deploy the AESO extractor to Azure Functions (Flex Consumption).
#
#   az login                      # once
#   azure/deploy.sh               # infra + secrets + code (idempotent; re-run to update)
#   CODE_ONLY=1 azure/deploy.sh   # just redeploy the function code
#
# Secrets come from .env and are written to Key Vault through a private temp file,
# so they never appear in command-line arguments or shell history.
set -euo pipefail

RG="${RG:-rg-alberta-power}"
LOCATION="${LOCATION:-canadacentral}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

set -a; source .env; set +a
for v in AESO_API_KEY DATABRICKS_HOST DATABRICKS_TOKEN; do
  [[ -n "${!v:-}" ]] || { echo "missing $v in .env" >&2; exit 1; }
done

az account show --query "{subscription:name, user:user.name}" -o tsv

if [[ -z "${CODE_ONLY:-}" ]]; then
  if ! az functionapp list-flexconsumption-locations --query "[].name" -o tsv | tr -d ' ' | grep -qix "${LOCATION// /}"; then
    echo "Flex Consumption is not available in $LOCATION; set LOCATION to one of:" >&2
    az functionapp list-flexconsumption-locations --query "[].name" -o tsv >&2
    exit 1
  fi

  # A new subscription has none of these providers registered; registering is idempotent.
  echo "== resource providers"
  for ns in Microsoft.Web Microsoft.KeyVault Microsoft.Storage Microsoft.Insights Microsoft.OperationalInsights; do
    az provider register -n "$ns" --wait -o none
  done

  echo "== resource group $RG ($LOCATION)"
  az group create -n "$RG" -l "$LOCATION" -o none

  echo "== infrastructure (azure/main.bicep)"
  OID="$(az ad signed-in-user show --query id -o tsv)"
  az deployment group create -g "$RG" -n main -f azure/main.bicep \
    -p location="$LOCATION" deployerObjectId="$OID" -o none
fi

APP="$(az deployment group show -g "$RG" -n main --query properties.outputs.functionAppName.value -o tsv)"
KV="$(az deployment group show -g "$RG" -n main --query properties.outputs.keyVaultName.value -o tsv)"
echo "function app: $APP   key vault: $KV"

if [[ -z "${CODE_ONLY:-}" ]]; then
  echo "== secrets"
  tmp="$(mktemp)"; chmod 600 "$tmp"; trap 'rm -f "$tmp"' EXIT
  for pair in aeso-api-key:AESO_API_KEY databricks-host:DATABRICKS_HOST databricks-token:DATABRICKS_TOKEN; do
    name="${pair%%:*}"; var="${pair#*:}"
    printf %s "${!var}" > "$tmp"
    # New role assignments take a minute or two to apply: retry until the write is allowed.
    for i in $(seq 1 12); do
      if az keyvault secret set --vault-name "$KV" -n "$name" --file "$tmp" --encoding utf-8 -o none 2>/dev/null; then
        echo "  set $name"; break
      fi
      [[ $i -eq 12 ]] && { echo "could not write $name to $KV" >&2; exit 1; }
      sleep 15
    done
  done
  : > "$tmp"
fi

echo "== code"
python3 azure/build_package.py --out build/function_app.zip
az functionapp deployment source config-zip -g "$RG" -n "$APP" \
  --src build/function_app.zip --build-remote true -o none

# Key Vault references are resolved at startup: restart so new secret values are picked up.
az functionapp restart -g "$RG" -n "$APP" -o none
echo "== functions"
az functionapp function list -g "$RG" -n "$APP" --query "[].name" -o tsv
