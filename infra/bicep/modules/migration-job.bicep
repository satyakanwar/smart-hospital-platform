@description('Container Apps job that runs one service\'s Alembic migrations; the pipeline starts it before shifting traffic.')
param location string
param environmentId string
param name string
param image string
param identityId string
param identityClientId string
param acrLoginServer string
param keyVaultUri string
param env array = []
@description('Key Vault secret holding the database URL; defaults to <name>-database-url')
param dbSecretName string = '${name}-database-url'

resource job 'Microsoft.App/jobs@2024-03-01' = {
  name: 'migrate-${name}'
  location: location
  identity: { type: 'UserAssigned', userAssignedIdentities: { '${identityId}': {} } }
  properties: {
    environmentId: environmentId
    workloadProfileName: 'Consumption'
    configuration: {
      triggerType: 'Manual'
      replicaTimeout: 600
      replicaRetryLimit: 1
      manualTriggerConfig: { parallelism: 1, replicaCompletionCount: 1 }
      registries: [ { server: acrLoginServer, identity: identityId } ]
      secrets: [ { name: 'database-url', keyVaultUrl: '${keyVaultUri}secrets/${dbSecretName}', identity: identityId } ]
    }
    template: {
      containers: [ {
        name: 'migrate'
        image: image
        command: [ 'alembic', 'upgrade', 'head' ]
        resources: { cpu: json('0.25'), memory: '0.5Gi' }
        env: concat(env, [ { name: 'DATABASE_URL', secretRef: 'database-url' }, { name: 'AZURE_CLIENT_ID', value: identityClientId } ])
      } ]
    }
  }
}
