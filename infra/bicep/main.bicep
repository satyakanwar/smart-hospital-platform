// CityCare Smart Hospital Platform - Azure foundation and workloads (resource-group scope).
// Deploy: az deployment group create -g <rg> -f infra/bicep/main.bicep -p infra/bicep/parameters/dev.bicepparam
targetScope = 'resourceGroup'

@description('Short environment name used in resource names, e.g. dev')
param env string = 'dev'
param location string = resourceGroup().location
@description('Region for Azure OpenAI; model availability differs by region, so it can differ from the rest')
param openAiLocation string = location
@description('Existing Azure OpenAI / Foundry account in this resource group to reuse; empty creates a new one')
param openAiAccountName string = ''
param chatModel string = 'gpt-5-mini'
param chatModelVersion string = '2025-08-07'
param embedModel string = 'text-embedding-3-small'
param embedModelVersion string = '1'
@description('Deployment names inside an existing account (default: the model names)')
param chatDeploymentName string = chatModel
param embedDeploymentName string = embedModel
param openAiSku string = 'GlobalStandard'
param chatCapacity int = 30
param embedCapacity int = 30
@description('Container image tag (Git commit SHA from CI)')
param imageTag string = 'latest'
param alertEmail string
param publisherEmail string
param postgresAdminLogin string = 'pgadmin'
@secure()
param postgresAdminPassword string
@description('Set false for the first run, before images exist in ACR.')
param deployApps bool = true
param apimSku string = 'Developer'
@description('false: the platform gateway is the public API entry (no API Management), e.g. when Microsoft.ApiManagement cannot be registered')
param enableApim bool = true
@description('false: events go through the PostgreSQL broker on the same server instead of Azure Service Bus')
param enableServiceBus bool = true
param monthlyBudget int = 300
@description('Object id of whoever runs the deployment (az ad signed-in-user show --query id -o tsv)')
param deployerPrincipalId string = ''
@allowed([ 'User', 'ServicePrincipal' ])
param deployerPrincipalType string = 'User'
param budgetStartDate string = '${utcNow('yyyy-MM')}-01'

var suffix = uniqueString(resourceGroup().id)
var prefix = 'smarthosp-${env}'
var services = [
  { name: 'identity', db: 'identity_db', publishes: false, consumes: false, secrets: [ 'SERVICE_CLIENTS=service-clients', 'JWT_PRIVATE_KEY=jwt-private-key', 'BOOTSTRAP_ADMIN_PASSWORD=bootstrap-admin-password' ] }
  { name: 'patient', db: 'patient_db', publishes: true, consumes: false, secrets: [ 'SERVICE_CLIENT_SECRET=service-client-secret-patient' ] }
  { name: 'staff', db: 'staff_db', publishes: true, consumes: true, secrets: [] }
  { name: 'appointment', db: 'appointment_db', publishes: true, consumes: true, secrets: [] }
  { name: 'emr', db: 'emr_db', publishes: true, consumes: true, secrets: [] }
  { name: 'lab', db: 'lab_db', publishes: true, consumes: true, secrets: [] }
  { name: 'pharmacy', db: 'pharmacy_db', publishes: true, consumes: true, secrets: [ 'SERVICE_CLIENT_SECRET=service-client-secret-pharmacy' ] }
  { name: 'billing', db: 'billing_db', publishes: true, consumes: true, secrets: [ 'SERVICE_CLIENT_SECRET=service-client-secret-billing' ] }
  { name: 'bed', db: 'bed_db', publishes: true, consumes: false, secrets: [] }
  { name: 'notification', db: 'notification_db', publishes: true, consumes: true, secrets: [ 'SERVICE_CLIENT_SECRET=service-client-secret-notification' ] }
]
var agentNames = [ 'concierge', 'triage', 'clinical-docs', 'lab-results', 'pharmacy-safety', 'billing-insurance', 'operations' ]
var identityNames = concat(map(services, s => s.name), [ 'gateway', 'mcp-tools', 'orchestrator', 'portal' ], map(agentNames, a => 'agent-${a}'))
var databases = concat(map(services, s => s.db), [ 'agent_db' ], enableServiceBus ? [] : [ 'broker_db' ])

module monitoring 'modules/monitoring.bicep' = {
  name: 'monitoring'
  params: { location: location, prefix: prefix, alertEmail: alertEmail }
}
module ids 'modules/identities.bicep' = {
  name: 'identities'
  params: { location: location, prefix: prefix, names: identityNames }
}
module acr 'modules/acr.bicep' = {
  name: 'acr'
  params: { location: location, name: 'acrsmarthosp${suffix}' }
}
module kv 'modules/keyvault.bicep' = {
  name: 'keyvault'
  params: {
    location: location, name: 'kv-sh-${take(suffix, 12)}', workspaceId: monitoring.outputs.workspaceId
    deployerPrincipalId: deployerPrincipalId, deployerPrincipalType: deployerPrincipalType, purgeProtection: env == 'prod'
  }
}
module pg 'modules/postgres.bicep' = {
  name: 'postgres'
  params: {
    location: location, name: 'pg-${prefix}-${suffix}', adminLogin: postgresAdminLogin
    adminPassword: postgresAdminPassword, databases: databases, workspaceId: monitoring.outputs.workspaceId
  }
}
module sb 'modules/servicebus.bicep' = if (enableServiceBus) {
  name: 'servicebus'
  params: {
    location: location, name: 'sb-${prefix}-${suffix}', workspaceId: monitoring.outputs.workspaceId
    topology: loadJsonContent('parameters/servicebus-topology.json')
  }
}
module storage 'modules/storage.bicep' = {
  name: 'storage'
  params: { location: location, name: 'stsh${take(suffix, 18)}' }
}
module aoai 'modules/openai.bicep' = if (empty(openAiAccountName)) {
  name: 'openai'
  params: {
    location: openAiLocation, name: 'aoai-${prefix}-${suffix}', sku: openAiSku
    chatModel: chatModel, chatModelVersion: chatModelVersion, chatCapacity: chatCapacity
    embedModel: embedModel, embedModelVersion: embedModelVersion, embedCapacity: embedCapacity
  }
}
resource existingAoai 'Microsoft.CognitiveServices/accounts@2024-10-01' existing = if (!empty(openAiAccountName)) {
  name: openAiAccountName
}
var aoaiName = empty(openAiAccountName) ? 'aoai-${prefix}-${suffix}' : openAiAccountName
var aoaiEndpoint = empty(openAiAccountName) ? aoai!.outputs.endpoint : existingAoai!.properties.endpoint
var aoaiId = empty(openAiAccountName) ? aoai!.outputs.id : existingAoai!.id
var chatDeployment = empty(openAiAccountName) ? aoai!.outputs.chatDeployment : chatDeploymentName
var embedDeployment = empty(openAiAccountName) ? aoai!.outputs.embedDeployment : embedDeploymentName

module search 'modules/search.bicep' = {
  name: 'search'
  params: { location: location, name: 'srch-${prefix}-${suffix}' }
}

resource law 'Microsoft.OperationalInsights/workspaces@2023-09-01' existing = { name: 'law-${prefix}' }
module cae 'modules/containerapps-env.bicep' = {
  name: 'cae'
  params: {
    location: location, name: 'cae-${prefix}', workspaceCustomerId: monitoring.outputs.workspaceCustomerId
    workspaceSharedKey: law.listKeys().primarySharedKey
  }
}

// --- role assignments (least privilege) -----------------------------------------------------------
module roles 'modules/roles.bicep' = [for (n, i) in identityNames: {
  name: 'roles-${n}'
  params: {
    principalId: ids.outputs.identities[i].principalId
    acrName: acr.outputs.name
    keyVaultName: kv.outputs.name
    serviceBusName: enableServiceBus ? sb!.outputs.name : ''
    sendMessages: contains(map(filter(services, s => s.publishes), s => s.name), n) || n == 'orchestrator'
    receiveMessages: contains(map(filter(services, s => s.consumes), s => s.name), n) || n == 'orchestrator'
    storageName: contains([ 'billing', 'orchestrator' ], n) ? 'stsh${take(suffix, 18)}' : ''
    openAiName: startsWith(n, 'agent-') || n == 'orchestrator' ? aoaiName : ''
    searchName: startsWith(n, 'agent-') || n == 'orchestrator' ? 'srch-${prefix}-${suffix}' : ''
    searchWrite: n == 'orchestrator'
  }
  dependsOn: [ storage, aoai, search ]
}]

// --- workloads -------------------------------------------------------------------------------------
var commonEnv = [
  { name: 'ENVIRONMENT', value: env }
  { name: 'MESSAGING_BACKEND', value: enableServiceBus ? 'servicebus' : 'pg' }
  { name: 'SERVICEBUS_NAMESPACE', value: enableServiceBus ? sb!.outputs.fqdn : '' }
  { name: 'JWT_JWKS_URL', value: 'https://identity.internal.${cae.outputs.defaultDomain}/.well-known/jwks.json' }
  { name: 'IDENTITY_URL', value: 'https://identity.internal.${cae.outputs.defaultDomain}' }
  { name: 'TOPOLOGY_FILE', value: '/srv/events/topology.yaml' }
]
var urlEnv = map(concat(map(services, x => x.name), [ 'orchestrator', 'mcp-tools' ]), s => {
  name: '${toUpper(replace(s, '-', '_'))}_URL'
  value: 'https://${s}.internal.${cae.outputs.defaultDomain}'
})
var platformSecrets = concat([ 'PATIENT_REF_HMAC_KEY=patient-ref-hmac-key', 'APPLICATIONINSIGHTS_CONNECTION_STRING=appinsights-connection-string' ],
  enableServiceBus ? [] : [ 'BROKER_DATABASE_URL=broker-database-url' ])

module serviceApps 'modules/containerapp.bicep' = [for (s, i) in services: if (deployApps) {
  name: 'app-${s.name}'
  params: {
    location: location, environmentId: cae.outputs.id, name: s.name
    image: '${acr.outputs.loginServer}/${s.name}:${imageTag}'
    identityId: ids.outputs.identities[i].id, identityClientId: ids.outputs.identities[i].clientId
    acrLoginServer: acr.outputs.loginServer, keyVaultUri: kv.outputs.uri
    env: concat(commonEnv, urlEnv, [ { name: 'SERVICE_NAME', value: '${s.name}-service' }, { name: 'SERVICE_CLIENT_ID', value: '${s.name}-service' } ],
      s.name == 'identity' ? [ { name: 'BOOTSTRAP_ADMIN_USERNAME', value: 'admin' } ] : [],
      s.name == 'billing' ? [ { name: 'STORAGE_BACKEND', value: 'blob' }, { name: 'BLOB_ACCOUNT_URL', value: storage.outputs.blobEndpoint } ] : [])
    kvSecrets: concat(platformSecrets, [ 'DATABASE_URL=${s.name}-database-url' ], s.secrets)
    minReplicas: contains([ 'identity', 'appointment', 'staff' ], s.name) ? 1 : 0
    maxReplicas: s.name == 'appointment' ? 10 : 5
    serviceBusScale: !enableServiceBus ? {} : (s.name == 'notification' ? { namespace: sb!.outputs.name, topic: 'appointment-events', subscription: 'notification-service' } : (s.name == 'billing' ? { namespace: sb!.outputs.name, topic: 'bed-events', subscription: 'billing-service' } : {}))
  }
  dependsOn: [ roles ]
}]

module gateway 'modules/containerapp.bicep' = if (deployApps) {
  name: 'app-gateway'
  params: {
    location: location, environmentId: cae.outputs.id, name: 'gateway'
    image: '${acr.outputs.loginServer}/gateway:${imageTag}', external: true
    identityId: ids.outputs.identities[10].id, identityClientId: ids.outputs.identities[10].clientId
    acrLoginServer: acr.outputs.loginServer, keyVaultUri: kv.outputs.uri
    env: concat(commonEnv, urlEnv, [ { name: 'MESSAGING_BACKEND', value: 'none' }, { name: 'SERVICE_NAME', value: 'api-gateway' } ])
    kvSecrets: platformSecrets
    minReplicas: 1, maxReplicas: 10
  }
  dependsOn: [ roles ]
}

module mcp 'modules/containerapp.bicep' = if (deployApps) {
  name: 'app-mcp-tools'
  params: {
    location: location, environmentId: cae.outputs.id, name: 'mcp-tools'
    image: '${acr.outputs.loginServer}/mcp-tools:${imageTag}'
    identityId: ids.outputs.identities[11].id, identityClientId: ids.outputs.identities[11].clientId
    acrLoginServer: acr.outputs.loginServer, keyVaultUri: kv.outputs.uri
    env: concat(commonEnv, urlEnv, [ { name: 'MESSAGING_BACKEND', value: 'none' } ])
    kvSecrets: platformSecrets
  }
  dependsOn: [ roles ]
}

var aiEnv = [
  { name: 'LLM_PROVIDER', value: 'azure' }
  { name: 'AOAI_ENDPOINT', value: aoaiEndpoint }
  { name: 'CHAT_DEPLOYMENT', value: chatDeployment }
  { name: 'CHAT_MODEL', value: chatModel }
  { name: 'EMBED_DEPLOYMENT', value: embedDeployment }
  { name: 'RAG_BACKEND', value: 'azure' }
  { name: 'SEARCH_ENDPOINT', value: search.outputs.endpoint }
  { name: 'MCP_TOOLS_URL', value: 'https://mcp-tools.internal.${cae.outputs.defaultDomain}' }
]

module orchestrator 'modules/containerapp.bicep' = if (deployApps) {
  name: 'app-orchestrator'
  params: {
    location: location, environmentId: cae.outputs.id, name: 'orchestrator'
    image: '${acr.outputs.loginServer}/orchestrator:${imageTag}'
    identityId: ids.outputs.identities[12].id, identityClientId: ids.outputs.identities[12].clientId
    acrLoginServer: acr.outputs.loginServer, keyVaultUri: kv.outputs.uri
    env: concat(commonEnv, urlEnv, aiEnv, [ { name: 'SERVICE_CLIENT_ID', value: 'agent-platform' } ],
      map(agentNames, a => { name: 'A2A_${toUpper(replace(a, '-', '_'))}_URL', value: 'https://agent-${a}.internal.${cae.outputs.defaultDomain}' }))
    kvSecrets: concat(platformSecrets, [ 'DATABASE_URL=agent-database-url', 'SERVICE_CLIENT_SECRET=service-client-secret-agent' ])
    maxReplicas: 5
  }
  dependsOn: [ roles ]
}

module agents 'modules/containerapp.bicep' = [for (a, i) in agentNames: if (deployApps) {
  name: 'app-agent-${a}'
  params: {
    location: location, environmentId: cae.outputs.id, name: 'agent-${a}'
    image: '${acr.outputs.loginServer}/agent-host:${imageTag}'
    identityId: ids.outputs.identities[14 + i].id, identityClientId: ids.outputs.identities[14 + i].clientId
    acrLoginServer: acr.outputs.loginServer, keyVaultUri: kv.outputs.uri
    env: concat(commonEnv, aiEnv, [ { name: 'AGENT_NAME', value: replace(a, '-', '_') }, { name: 'MESSAGING_BACKEND', value: 'none' } ])
    kvSecrets: platformSecrets
    minReplicas: 0, maxReplicas: 5
  }
  dependsOn: [ roles ]
}]

module migrations 'modules/migration-job.bicep' = [for (s, i) in services: if (deployApps) {
  name: 'job-migrate-${s.name}'
  params: {
    location: location, environmentId: cae.outputs.id, name: s.name
    image: '${acr.outputs.loginServer}/${s.name}:${imageTag}'
    identityId: ids.outputs.identities[i].id, identityClientId: ids.outputs.identities[i].clientId
    acrLoginServer: acr.outputs.loginServer, keyVaultUri: kv.outputs.uri, env: commonEnv
  }
  dependsOn: [ roles ]
}]

module orchestratorMigration 'modules/migration-job.bicep' = if (deployApps) {
  name: 'job-migrate-orchestrator'
  params: {
    location: location, environmentId: cae.outputs.id, name: 'orchestrator', dbSecretName: 'agent-database-url'
    image: '${acr.outputs.loginServer}/orchestrator:${imageTag}'
    identityId: ids.outputs.identities[12].id, identityClientId: ids.outputs.identities[12].clientId
    acrLoginServer: acr.outputs.loginServer, keyVaultUri: kv.outputs.uri, env: commonEnv
  }
  dependsOn: [ roles ]
}

resource appi 'Microsoft.Insights/components@2020-02-02' existing = { name: 'appi-${prefix}' }
module apim 'modules/apim.bicep' = if (deployApps && enableApim) {
  name: 'apim'
  params: {
    location: location, name: 'apim-${prefix}-${suffix}', publisherEmail: publisherEmail, sku: apimSku
    gatewayBackendUrl: 'https://${gateway!.outputs.fqdn}'
    appInsightsId: monitoring.outputs.appInsightsId
    appInsightsInstrumentationKey: appi.properties.InstrumentationKey
  }
}

module portal 'modules/containerapp.bicep' = if (deployApps) {
  name: 'app-portal'
  params: {
    location: location, environmentId: cae.outputs.id, name: 'portal', external: true, targetPort: 8080
    image: '${acr.outputs.loginServer}/portal:${imageTag}'
    identityId: ids.outputs.identities[13].id, identityClientId: ids.outputs.identities[13].clientId
    acrLoginServer: acr.outputs.loginServer, keyVaultUri: kv.outputs.uri
    env: [ { name: 'API_UPSTREAM', value: enableApim ? apim!.outputs.gatewayUrl : 'https://${gateway!.outputs.fqdn}' } ]
    cpu: '0.25', memory: '0.5Gi'
  }
  dependsOn: [ roles ]
}

module alerts 'modules/alerts.bicep' = {
  name: 'alerts'
  params: {
    location: location, prefix: prefix, appInsightsId: monitoring.outputs.appInsightsId
    workspaceId: monitoring.outputs.workspaceId, actionGroupId: monitoring.outputs.actionGroupId
    serviceBusId: enableServiceBus ? sb!.outputs.id : '', postgresId: pg.outputs.id, openAiId: aoaiId
    gatewayHealthUrl: deployApps ? 'https://${gateway!.outputs.fqdn}/health' : ''
  }
}

module workbooks 'modules/workbooks.bicep' = {
  name: 'workbooks'
  params: { location: location, appInsightsId: monitoring.outputs.appInsightsId, workspaceId: monitoring.outputs.workspaceId }
}

resource budget 'Microsoft.Consumption/budgets@2023-11-01' = {
  name: 'budget-${prefix}'
  properties: {
    category: 'Cost'
    amount: monthlyBudget
    timeGrain: 'Monthly'
    timePeriod: { startDate: budgetStartDate }
    notifications: {
      actual80: { enabled: true, operator: 'GreaterThan', threshold: 80, contactEmails: [ alertEmail ] }
      actual100: { enabled: true, operator: 'GreaterThan', threshold: 100, contactEmails: [ alertEmail ] }
    }
  }
}

output acrLoginServer string = acr.outputs.loginServer
output keyVaultName string = kv.outputs.name
output postgresFqdn string = pg.outputs.fqdn
output serviceBusNamespace string = enableServiceBus ? sb!.outputs.fqdn : ''
// Public API entry: API Management when enabled, otherwise the platform gateway.
output apimGatewayUrl string = !deployApps ? '' : (enableApim ? apim!.outputs.gatewayUrl : 'https://${gateway!.outputs.fqdn}')
output portalUrl string = deployApps ? 'https://${portal!.outputs.fqdn}' : ''
