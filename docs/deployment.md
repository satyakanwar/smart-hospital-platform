# Deploying to Azure

> Not yet executed. The templates compile (`az bicep build`) and the scripts pass syntax checks, but no
> deployment has been run against a subscription. Expect to fix first-run issues such as region quota for
> Azure OpenAI models, APIM provisioning time (30–45 minutes for the Developer tier), and the KEDA Service Bus
> scale rule, which may need more than the Data Receiver role to read queue counts; if the rule reports an
> authorisation error, give that app's identity the Azure Service Bus Data Owner role on the namespace or remove
> the rule.

## What gets created (one resource group per environment)

Log Analytics + workspace-based Application Insights, action group, alert rules, 6 workbooks · user-assigned
managed identities (one per app) · Azure Container Registry · Key Vault (RBAC mode) · PostgreSQL Flexible
Server with 11 databases · Service Bus Standard (10 topics, 22 SQL-filtered subscriptions) · Storage (invoices,
knowledge) · Azure OpenAI (gpt-5-mini + text-embedding-3-small, GlobalStandard) · Azure AI Search · Container Apps environment
with 21 apps and 11 migration jobs · API Management (Developer) · monthly budget alert.

Least-privilege role assignments: AcrPull for every app; Key Vault Secrets User; Service Bus Data Sender only
for publishers and Data Receiver only for consumers; Storage Blob Data Contributor only for billing and the
orchestrator; Cognitive Services OpenAI User and Search Index Data Reader only for agents and the orchestrator
(Search Index Data Contributor for the orchestrator, which ingests documents).

## Reduced mode (no API Management / Service Bus)

If `Microsoft.ApiManagement` or `Microsoft.ServiceBus` cannot be registered on the subscription (common for lab
accounts), set `ENABLE_APIM=false` and/or `ENABLE_SERVICEBUS=false` before deploying. The platform gateway (same
JWT, rate-limit and size-limit policies as the APIM policy) then becomes the public API entry, and events go
through the PostgreSQL broker in database `broker_db` on the same Flexible Server, with the same topics,
dead-lettering and redrive. Everything else is unchanged. Switch back by registering the providers and deploying
again with both flags `true`.

## One-time setup

1. Create an Entra app registration (or user-assigned identity) for GitHub with a federated credential for
   `repo:<org>/<repo>:environment:dev`, and give it **Contributor** and **Role Based Access Control
   Administrator** (limited to the roles above) on the resource group.
2. GitHub environment `dev` → variables: `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID`,
   `AZURE_RG`, `AZURE_LOCATION` (for example `centralindia`), `ALERT_EMAIL`, `APIM_PUBLISHER_EMAIL`;
   secrets: `POSTGRES_ADMIN_PASSWORD`, `SMOKE_ADMIN_PASSWORD` (set after step 3 from Key Vault
   `bootstrap-admin-password`).
3. Run the **deploy** workflow (Actions → deploy → Run workflow). It performs:
   foundation (no apps) → `seed_keyvault.sh` (per-service database roles and every runtime secret, generated in
   the runner and written straight to Key Vault) → `az acr build` for 15 images → apps and migration jobs →
   migrations → smoke test through APIM → traffic to the new revisions, or rollback to the previous ones if
   the smoke test fails.

From a workstation instead: `RG=... POSTGRES_ADMIN_PASSWORD=... ALERT_EMAIL=... APIM_PUBLISHER_EMAIL=...
./infra/scripts/deploy.sh` (needs Azure CLI, psql, openssl).

## After the first deployment

- Load the knowledge base: sign in as admin → Admin → Knowledge → Ingest (or `POST /api/agents/v1/knowledge/ingest`).
- Seed synthetic data: `python data/synthetic/seed.py --gateway <APIM URL> --admin-password <bootstrap password>`.
- Restrict the gateway app's ingress to APIM's outbound IPs (output `publicIps` of the APIM module) and the
  portal's ingress as needed.
- Confirm alerts reach `ALERT_EMAIL` by triggering the availability test failure (stop the gateway revision).

## Cost guardrails (dev)

Most apps scale to zero; identity, appointment and staff keep one replica for login and booking latency.
PostgreSQL B1ms, Service Bus Standard, AI Search Basic and APIM Developer dominate the fixed cost. The budget
alert notifies at 80% and 100% of `monthlyBudget` (default 300 in the subscription's currency). Delete the
resource group when not in use.

## Production differences (not implemented here)

Zone-redundant PostgreSQL and Service Bus Premium with private endpoints and a VNet-integrated Container Apps
environment; APIM Standard v2 or Premium; Entra ID for staff and Entra External ID for patients; Defender for
Cloud; customer-managed keys if required by policy.
