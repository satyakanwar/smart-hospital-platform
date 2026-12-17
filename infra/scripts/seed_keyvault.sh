#!/usr/bin/env bash
# Create per-service PostgreSQL roles and store every runtime secret in Key Vault.
# Idempotent: existing Key Vault secrets are kept unless ROTATE=1. Secret values are generated here,
# written straight to Key Vault and never echoed. Requires: az (logged in), psql, openssl.
#
#   RG=rg-smarthosp-dev POSTGRES_ADMIN_PASSWORD=... ./infra/scripts/seed_keyvault.sh
set -euo pipefail
: "${RG:?set RG to the resource group}"
: "${POSTGRES_ADMIN_PASSWORD:?set POSTGRES_ADMIN_PASSWORD}"
DEPLOYMENT=${DEPLOYMENT:-main}
ROTATE=${ROTATE:-0}

out() { az deployment group show -g "$RG" -n "$DEPLOYMENT" --query "properties.outputs.$1.value" -o tsv; }
KV=$(out keyVaultName); PG_FQDN=$(out postgresFqdn)
PG_ADMIN=${POSTGRES_ADMIN_LOGIN:-pgadmin}
gen() { openssl rand -base64 36 | tr -d '/+=\n' | cut -c1-40; }

put() {  # put <name> <value> : set unless it exists (or ROTATE=1)
  if [[ "$ROTATE" != 1 ]] && az keyvault secret show --vault-name "$KV" -n "$1" >/dev/null 2>&1; then
    echo "  keep   $1"; return; fi
  az keyvault secret set --vault-name "$KV" -n "$1" --value "$2" --output none; echo "  set    $1"
}
get() { az keyvault secret show --vault-name "$KV" -n "$1" --query value -o tsv; }

echo "Key Vault: $KV  PostgreSQL: $PG_FQDN"
MYIP=$(curl -fsS https://api.ipify.org)
az postgres flexible-server firewall-rule create -g "$RG" -n "${PG_FQDN%%.*}" --rule-name seed-runner \
  --start-ip-address "$MYIP" --end-ip-address "$MYIP" --output none
trap 'az postgres flexible-server firewall-rule delete -g "$RG" -n "${PG_FQDN%%.*}" --rule-name seed-runner --yes --output none' EXIT

declare -A DBS=([identity]=identity_db [patient]=patient_db [staff]=staff_db [appointment]=appointment_db
  [emr]=emr_db [lab]=lab_db [pharmacy]=pharmacy_db [billing]=billing_db [bed]=bed_db
  [notification]=notification_db [agent]=agent_db)
for svc in "${!DBS[@]}"; do
  db=${DBS[$svc]}; role="${svc}_svc"
  put "${svc}-db-password" "$(gen)"
  pw=$(get "${svc}-db-password")
  PGPASSWORD="$POSTGRES_ADMIN_PASSWORD" psql "host=$PG_FQDN user=$PG_ADMIN dbname=postgres sslmode=require" -v ON_ERROR_STOP=1 -q <<SQL
DO \$\$ BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '$role') THEN CREATE ROLE $role LOGIN; END IF;
END \$\$;
ALTER ROLE $role PASSWORD '$pw';
GRANT CONNECT, CREATE ON DATABASE $db TO $role;
REVOKE CONNECT ON DATABASE $db FROM PUBLIC;
\c $db
GRANT ALL ON SCHEMA public TO $role;
SQL
  put "${svc}-database-url" "postgresql+asyncpg://${role}:${pw}@${PG_FQDN}:5432/${db}?ssl=require"
done

CLIENTS=(notification-service pharmacy-service billing-service patient-service agent-platform)
for c in "${CLIENTS[@]}"; do put "service-client-secret-${c%%-*}" "$(gen)"; done
pairs=""; for c in "${CLIENTS[@]}"; do pairs+="${c}=$(get "service-client-secret-${c%%-*}");"; done
put service-clients "${pairs%;}"
put patient-ref-hmac-key "$(openssl rand -base64 48 | tr -d '\n')"
put bootstrap-admin-password "Adm-$(gen)"
if ! az keyvault secret show --vault-name "$KV" -n jwt-private-key >/dev/null 2>&1 || [[ "$ROTATE" == 1 ]]; then
  key=$(openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:3072 2>/dev/null)
  az keyvault secret set --vault-name "$KV" -n jwt-private-key --value "$key" --output none; echo "  set    jwt-private-key"
fi
AI=$(az monitor app-insights component show -g "$RG" --query "[0].connectionString" -o tsv)
put appinsights-connection-string "$AI"
echo "Done. Retrieve the bootstrap admin password with: az keyvault secret show --vault-name $KV -n bootstrap-admin-password"
