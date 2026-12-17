@description('Least-privilege role assignments for one managed identity.')
param principalId string
param acrName string
param keyVaultName string
param serviceBusName string = ''
param sendMessages bool = false
param receiveMessages bool = false
param storageName string = ''
param openAiName string = ''
param searchName string = ''
param searchWrite bool = false

var roles = {
  acrPull: '7f951dda-4ed3-4680-a7ca-43fe172d538d'
  kvSecretsUser: '4633458b-17de-408a-b874-0445c86b69e6'
  sbSender: '69a216fc-b8fb-44d8-bc22-1f3c2cd27a39'
  sbReceiver: '4f6d3b9b-027b-4f4c-9142-0e5a2a2247e0'
  blobContributor: 'ba92f5b4-2d11-453d-a403-e96b0029c9fe'
  openAiUser: '5e0bd9bd-7b93-4f28-af87-19fc36ad61bd'
  searchReader: '1407120a-92aa-4202-b7e9-c0e197c71c8f'
  searchContributor: '8ebe5a00-799e-43f5-93ac-243d3dce84a7'
  searchServiceContributor: '7ca78c08-252a-4471-8644-bb5ff32d4ba0'
}

resource acr 'Microsoft.ContainerRegistry/registries@2023-07-01' existing = { name: acrName }
resource kv 'Microsoft.KeyVault/vaults@2023-07-01' existing = { name: keyVaultName }
resource sb 'Microsoft.ServiceBus/namespaces@2022-10-01-preview' existing = if (!empty(serviceBusName)) { name: serviceBusName }
resource sa 'Microsoft.Storage/storageAccounts@2023-05-01' existing = if (!empty(storageName)) { name: storageName }
resource aoai 'Microsoft.CognitiveServices/accounts@2024-10-01' existing = if (!empty(openAiName)) { name: openAiName }
resource search 'Microsoft.Search/searchServices@2023-11-01' existing = if (!empty(searchName)) { name: searchName }

resource pull 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(acr.id, principalId, roles.acrPull)
  scope: acr
  properties: { principalId: principalId, principalType: 'ServicePrincipal', roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.acrPull) }
}
resource secretsUser 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(kv.id, principalId, roles.kvSecretsUser)
  scope: kv
  properties: { principalId: principalId, principalType: 'ServicePrincipal', roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.kvSecretsUser) }
}
resource sender 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (sendMessages && !empty(serviceBusName)) {
  name: guid(sb.id, principalId, roles.sbSender)
  scope: sb
  properties: { principalId: principalId, principalType: 'ServicePrincipal', roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.sbSender) }
}
resource receiver 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (receiveMessages && !empty(serviceBusName)) {
  name: guid(sb.id, principalId, roles.sbReceiver)
  scope: sb
  properties: { principalId: principalId, principalType: 'ServicePrincipal', roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.sbReceiver) }
}
resource blob 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (!empty(storageName)) {
  name: guid(sa.id, principalId, roles.blobContributor)
  scope: sa
  properties: { principalId: principalId, principalType: 'ServicePrincipal', roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.blobContributor) }
}
resource openai 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (!empty(openAiName)) {
  name: guid(aoai.id, principalId, roles.openAiUser)
  scope: aoai
  properties: { principalId: principalId, principalType: 'ServicePrincipal', roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.openAiUser) }
}
resource searchRole 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (!empty(searchName)) {
  name: guid(search.id, principalId, searchWrite ? roles.searchContributor : roles.searchReader)
  scope: search
  properties: { principalId: principalId, principalType: 'ServicePrincipal', roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', searchWrite ? roles.searchContributor : roles.searchReader) }
}
// Creating or updating the knowledge index is a service-level operation (only the ingesting identity).
resource searchIndexAdmin 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (!empty(searchName) && searchWrite) {
  name: guid(search.id, principalId, roles.searchServiceContributor)
  scope: search
  properties: { principalId: principalId, principalType: 'ServicePrincipal', roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.searchServiceContributor) }
}
