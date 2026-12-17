@description('Log Analytics, workspace-based Application Insights and the on-call action group.')
param location string
param prefix string
param alertEmail string
param retentionDays int = 30

resource law 'Microsoft.OperationalInsights/workspaces@2023-09-01' = {
  name: 'law-${prefix}'
  location: location
  properties: {
    sku: { name: 'PerGB2018' }
    retentionInDays: retentionDays
  }
}

resource appi 'Microsoft.Insights/components@2020-02-02' = {
  name: 'appi-${prefix}'
  location: location
  kind: 'web'
  properties: {
    Application_Type: 'web'
    WorkspaceResourceId: law.id
    IngestionMode: 'LogAnalytics'
    DisableLocalAuth: false
  }
}

resource actionGroup 'Microsoft.Insights/actionGroups@2023-01-01' = {
  name: 'ag-${prefix}'
  location: 'global'
  properties: {
    groupShortName: 'shalerts'
    enabled: true
    emailReceivers: [ { name: 'oncall', emailAddress: alertEmail, useCommonAlertSchema: true } ]
  }
}

output workspaceId string = law.id
output workspaceCustomerId string = law.properties.customerId
output appInsightsId string = appi.id
output appInsightsName string = appi.name
output actionGroupId string = actionGroup.id
#disable-next-line outputs-should-not-contain-secrets
output appInsightsConnectionString string = appi.properties.ConnectionString
