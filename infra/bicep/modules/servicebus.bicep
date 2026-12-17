@description('Service Bus namespace, topics and filtered subscriptions generated from events/topology.yaml.')
param location string
param name string
param topology object
param workspaceId string

resource ns 'Microsoft.ServiceBus/namespaces@2022-10-01-preview' = {
  name: name
  location: location
  sku: { name: 'Standard', tier: 'Standard' }
  properties: { disableLocalAuth: true, minimumTlsVersion: '1.2' }
}

resource topics 'Microsoft.ServiceBus/namespaces/topics@2022-10-01-preview' = [for t in topology.topics: {
  parent: ns
  name: t.name
  properties: {
    defaultMessageTimeToLive: 'P14D'
    requiresDuplicateDetection: true
    duplicateDetectionHistoryTimeWindow: 'PT10M'
  }
}]

module subs 'servicebus-subscriptions.bicep' = [for (t, i) in topology.topics: {
  name: 'sbsubs-${t.name}'
  params: { namespaceName: ns.name, topicName: t.name, subscriptions: t.subscriptions }
  dependsOn: [ topics[i] ]
}]

resource diag 'Microsoft.Insights/diagnosticSettings@2021-05-01-preview' = {
  name: 'to-law'
  scope: ns
  properties: {
    workspaceId: workspaceId
    metrics: [ { category: 'AllMetrics', enabled: true } ]
    logs: [ { categoryGroup: 'allLogs', enabled: true } ]
  }
}

output id string = ns.id
output name string = ns.name
output fqdn string = '${ns.name}.servicebus.windows.net'
