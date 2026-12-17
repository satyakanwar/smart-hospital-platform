#!/usr/bin/env bash
# End-to-end Azure deployment from a workstation (the GitHub workflows do the same steps with OIDC).
#   RG=rg-smarthosp-dev LOCATION=centralindia ALERT_EMAIL=... APIM_PUBLISHER_EMAIL=... \
#   POSTGRES_ADMIN_PASSWORD=... ./infra/scripts/deploy.sh
# Steps: 1) foundation without apps  2) seed Key Vault  3) build images in ACR  4) apps + migrations  5) smoke.
set -euo pipefail
az config set extension.use_dynamic_install=yes_without_prompt --only-show-errors >/dev/null 2>&1 || true
: "${RG:?}"; : "${LOCATION:=centralindia}"; : "${POSTGRES_ADMIN_PASSWORD:?}"
export IMAGE_TAG=${IMAGE_TAG:-$(git rev-parse --short HEAD 2>/dev/null || date -u +%Y%m%d%H%M)}
# Whoever runs this gets Key Vault Secrets Officer on the vault (needed to seed secrets).
if [[ -z "${DEPLOYER_PRINCIPAL_ID:-}" ]]; then
  export DEPLOYER_PRINCIPAL_ID=$(az ad signed-in-user show --query id -o tsv)
  export DEPLOYER_PRINCIPAL_TYPE=User
fi
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
# Use an existing resource group (lab accounts often cannot create one); create it only if missing.
if az group show -n "$RG" --output none 2>/dev/null; then
  echo "using existing resource group $RG ($(az group show -n "$RG" --query location -o tsv))"
else
  az group create -n "$RG" -l "$LOCATION" --output none
fi

echo "== 1/5 foundation"
DEPLOY_APPS=false az deployment group create -g "$RG" -n main -f "$ROOT/infra/bicep/main.bicep" \
  -p "$ROOT/infra/bicep/parameters/dev.bicepparam" --output none
echo "== 2/5 Key Vault secrets"
RG=$RG "$ROOT/infra/scripts/seed_keyvault.sh"
echo "== 3/5 images ($IMAGE_TAG)"
ACR=$(az deployment group show -g "$RG" -n main --query properties.outputs.acrLoginServer.value -o tsv)
"$ROOT/infra/scripts/build_images.sh" "${ACR%%.*}" "$IMAGE_TAG"
echo "== 4/5 workloads"
DEPLOY_APPS=true az deployment group create -g "$RG" -n main -f "$ROOT/infra/bicep/main.bicep" \
  -p "$ROOT/infra/bicep/parameters/dev.bicepparam" --output none
for job in identity patient staff appointment emr lab pharmacy billing bed notification orchestrator; do
  az containerapp job start -g "$RG" -n "migrate-$job" --output none
done
"$ROOT/infra/scripts/wait_jobs.sh" "$RG"
echo "== 5/5 smoke"
APIM=$(az deployment group show -g "$RG" -n main --query properties.outputs.apimGatewayUrl.value -o tsv)
python3 -m pip install --user --quiet httpx
python3 "$ROOT/tests/smoke/smoke.py" --base-url "$APIM"
echo "Portal: $(az deployment group show -g "$RG" -n main --query properties.outputs.portalUrl.value -o tsv)"
