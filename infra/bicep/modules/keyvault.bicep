@description('Key Vault (RBAC mode). Secret values are written by infra/scripts/seed-keyvault.sh, never by templates.')
param location string
param name string
param workspaceId string
@description('Object id of the user or pipeline identity that runs the deployment; gets Key Vault Secrets Officer so it can seed secrets')
param deployerPrincipalId string = ''
@allowed([ 'User', 'ServicePrincipal' ])
param deployerPrincipalType string = 'User'
param purgeProtection bool = false

resource kv 'Microsoft.KeyVault/vaults@2023-07-01' = {
  name: name
  location: location
  properties: {
    tenantId: subscription().tenantId
    sku: { family: 'A', name: 'standard' }
    enableRbacAuthorization: true
    enableSoftDelete: true
    softDeleteRetentionInDays: 30
    enablePurgeProtection: purgeProtection ? true : null  // dev: allow delete and recreate under the same name
    publicNetworkAccess: 'Enabled'
  }
}

resource diag 'Microsoft.Insights/diagnosticSettings@2021-05-01-preview' = {
  name: 'to-law'
  scope: kv
  properties: {
    workspaceId: workspaceId
    logs: [ { categoryGroup: 'audit', enabled: true } ]
  }
}

resource deployerSecrets 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (!empty(deployerPrincipalId)) {
  name: guid(kv.id, deployerPrincipalId, 'kv-secrets-officer')
  scope: kv
  properties: {
    principalId: deployerPrincipalId
    principalType: deployerPrincipalType
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', 'b86a8fe4-44ce-4948-aee5-eccb2c155cd7')
  }
}

output id string = kv.id
output name string = kv.name
output uri string = kv.properties.vaultUri
