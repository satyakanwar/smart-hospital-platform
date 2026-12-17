@description('One container app: managed identity, Key Vault secret references, probes, scale rules.')
param location string
param environmentId string
param name string
param image string
param identityId string
param identityClientId string
param acrLoginServer string
param keyVaultUri string
param external bool = false
param targetPort int = 8000
param minReplicas int = 1
param maxReplicas int = 5
param cpu string = '0.5'
param memory string = '1Gi'
param env array = []
@description('Key Vault secret names to expose; each becomes an app secret and an env var (secret name upper-cased).')
param kvSecrets array = []
param allowedIpRanges array = []
@description('Optional KEDA Service Bus scale rule: { namespace, topic, subscription }')
param serviceBusScale object = {}

// Each entry is 'ENV_VAR_NAME=key-vault-secret-name'; the value is resolved by Container Apps
// through the app's managed identity, so no secret value appears in the template or pipeline.
var secrets = [for s in kvSecrets: {
  name: split(s, '=')[1]
  keyVaultUrl: '${keyVaultUri}secrets/${split(s, '=')[1]}'
  identity: identityId
}]
var secretEnv = [for s in kvSecrets: { name: split(s, '=')[0], secretRef: split(s, '=')[1] }]
var httpRule = [ { name: 'http', http: { metadata: { concurrentRequests: '50' } } } ]
var sbRule = empty(serviceBusScale) ? [] : [ {
  name: 'servicebus'
  custom: {
    type: 'azure-servicebus'
    identity: identityId
    metadata: {
      namespace: serviceBusScale.namespace
      topicName: serviceBusScale.topic
      subscriptionName: serviceBusScale.subscription
      messageCount: '20'
    }
  }
} ]

resource app 'Microsoft.App/containerApps@2024-03-01' = {
  name: name
  location: location
  identity: { type: 'UserAssigned', userAssignedIdentities: { '${identityId}': {} } }
  properties: {
    environmentId: environmentId
    workloadProfileName: 'Consumption'
    configuration: {
      activeRevisionsMode: 'Multiple'
      ingress: {
        external: external
        targetPort: targetPort
        transport: 'auto'
        allowInsecure: false
        ipSecurityRestrictions: [for (r, i) in allowedIpRanges: {
          name: 'allow-${i}'
          ipAddressRange: r
          action: 'Allow'
        }]
      }
      registries: [ { server: acrLoginServer, identity: identityId } ]
      secrets: secrets
    }
    template: {
      containers: [ {
        name: name
        image: image
        resources: { cpu: json(cpu), memory: memory }
        env: concat(env, secretEnv, [ { name: 'AZURE_CLIENT_ID', value: identityClientId } ])
        probes: [
          { type: 'Liveness', httpGet: { path: '/health', port: targetPort }, periodSeconds: 15, failureThreshold: 3 }
          { type: 'Readiness', httpGet: { path: '/ready', port: targetPort }, periodSeconds: 10, failureThreshold: 3 }
          { type: 'Startup', httpGet: { path: '/health', port: targetPort }, periodSeconds: 5, failureThreshold: 24 }
        ]
      } ]
      scale: { minReplicas: minReplicas, maxReplicas: maxReplicas, rules: concat(httpRule, sbRule) }
    }
  }
}

output fqdn string = app.properties.configuration.ingress.fqdn
output name string = app.name
