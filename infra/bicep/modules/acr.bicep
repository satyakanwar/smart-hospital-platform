param location string
param name string

resource acr 'Microsoft.ContainerRegistry/registries@2023-07-01' = {
  name: name
  location: location
  sku: { name: 'Basic' }
  properties: { adminUserEnabled: false }
}

output id string = acr.id
output loginServer string = acr.properties.loginServer
output name string = acr.name
