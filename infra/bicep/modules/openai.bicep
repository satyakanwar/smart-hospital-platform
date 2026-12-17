param location string
param name string
param chatModel string = 'gpt-4o-mini'
param chatModelVersion string = '2024-07-18'
param embedModel string = 'text-embedding-3-small'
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
  sku: { name: 'Standard', capacity: chatCapacity }
  properties: { model: { format: 'OpenAI', name: chatModel, version: chatModelVersion } }
}

resource embed 'Microsoft.CognitiveServices/accounts/deployments@2024-10-01' = {
  parent: aoai
  name: embedModel
  sku: { name: 'Standard', capacity: embedCapacity }
  properties: { model: { format: 'OpenAI', name: embedModel, version: '1' } }
  dependsOn: [ chat ]
}

output id string = aoai.id
output endpoint string = aoai.properties.endpoint
output chatDeployment string = chat.name
output embedDeployment string = embed.name
