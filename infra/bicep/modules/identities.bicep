@description('One user-assigned managed identity per container app (least privilege per service).')
param location string
param prefix string
param names array

resource ids 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = [for n in names: {
  name: 'id-${prefix}-${n}'
  location: location
}]

output identities array = [for (n, i) in names: {
  name: n
  id: ids[i].id
  principalId: ids[i].properties.principalId
  clientId: ids[i].properties.clientId
}]
