param location string
param name string
param workspaceCustomerId string
@secure()
param workspaceSharedKey string

resource cae 'Microsoft.App/managedEnvironments@2024-03-01' = {
  name: name
  location: location
  properties: {
    appLogsConfiguration: {
      destination: 'log-analytics'
      logAnalyticsConfiguration: { customerId: workspaceCustomerId, sharedKey: workspaceSharedKey }
    }
    workloadProfiles: [ { name: 'Consumption', workloadProfileType: 'Consumption' } ]
  }
}

output id string = cae.id
output defaultDomain string = cae.properties.defaultDomain
output staticIp string = cae.properties.staticIp
