param location string
param name string
// gpt-4o-mini (2024-07-18) is deprecated; gpt-5-mini 2025-08-07 is GA until July 2027.
param chatModel string = 'gpt-5-mini'
param chatModelVersion string = '2025-08-07'
param embedModel string = 'text-embedding-3-small'
param embedModelVersion string = '1'
@description('GlobalStandard, DataZoneStandard or Standard; quota is counted separately for each')
param sku string = 'GlobalStandard'
param chatCapacity int = 30
param embedCapacity int = 30

resource aoai 'Microsoft.CognitiveServices/accounts@2024-10-01' = {
  name: name
  location: location
  kind: 'OpenAI'
  sku: { name: 'S0' }
  properties: { customSubDomainName: name, disableLocalAuth: true, publicNetworkAccess: 'Enabled' }
}

resource chat 'Microsoft.CognitiveServices/accounts/deployments@2024-10-01' = {
  parent: aoai
  name: chatModel
  sku: { name: sku, capacity: chatCapacity }
  properties: { model: { format: 'OpenAI', name: chatModel, version: chatModelVersion } }
}

resource embed 'Microsoft.CognitiveServices/accounts/deployments@2024-10-01' = {
  parent: aoai
  name: embedModel
  sku: { name: sku, capacity: embedCapacity }
  properties: { model: { format: 'OpenAI', name: embedModel, version: embedModelVersion } }
  dependsOn: [ chat ]
}

output id string = aoai.id
output endpoint string = aoai.properties.endpoint
output chatDeployment string = chat.name
output embedDeployment string = embed.name
