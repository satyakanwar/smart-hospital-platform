@description('API Management in front of the platform: JWT validation, rate limiting, size limits, correlation id.')
param location string
param name string
param publisherEmail string
param sku string = 'Developer'
param gatewayBackendUrl string
param appInsightsId string
@secure()
param appInsightsInstrumentationKey string

resource apim 'Microsoft.ApiManagement/service@2023-09-01-preview' = {
  name: name
  location: location
  sku: { name: sku, capacity: sku == 'Consumption' ? 0 : 1 }
  identity: { type: 'SystemAssigned' }
  properties: { publisherEmail: publisherEmail, publisherName: 'CityCare Multi-Specialty Hospital' }
}

resource nvBackend 'Microsoft.ApiManagement/service/namedValues@2023-09-01-preview' = {
  parent: apim
  name: 'gateway-backend-url'
  properties: { displayName: 'gateway-backend-url', value: '${gatewayBackendUrl}/api' }
}

resource nvJwks 'Microsoft.ApiManagement/service/namedValues@2023-09-01-preview' = {
  parent: apim
  name: 'jwks-config-url'
  properties: { displayName: 'jwks-config-url', value: '${gatewayBackendUrl}/api/identity/.well-known/openid-configuration' }
}

resource logger 'Microsoft.ApiManagement/service/loggers@2023-09-01-preview' = {
  parent: apim
  name: 'appinsights'
  properties: { loggerType: 'applicationInsights', resourceId: appInsightsId, credentials: { instrumentationKey: appInsightsInstrumentationKey } }
}

resource api 'Microsoft.ApiManagement/service/apis@2023-09-01-preview' = {
  parent: apim
  name: 'citycare'
  properties: {
    displayName: 'CityCare Smart Hospital API'
    path: 'api'
    protocols: [ 'https' ]
    subscriptionRequired: false
    serviceUrl: '${gatewayBackendUrl}/api'
  }
}

resource ops 'Microsoft.ApiManagement/service/apis/operations@2023-09-01-preview' = [for m in [ 'GET', 'POST', 'PUT', 'PATCH', 'DELETE' ]: {
  parent: api
  name: toLower(m)
  properties: { displayName: m, method: m, urlTemplate: '/*' }
}]

resource policy 'Microsoft.ApiManagement/service/apis/policies@2023-09-01-preview' = {
  parent: api
  name: 'policy'
  properties: { format: 'rawxml', value: loadTextContent('../../apim/policies/api-policy.xml') }
  dependsOn: [ nvBackend, nvJwks ]
}

resource diag 'Microsoft.ApiManagement/service/apis/diagnostics@2023-09-01-preview' = {
  parent: api
  name: 'applicationinsights'
  properties: {
    loggerId: logger.id
    alwaysLog: 'allErrors'
    sampling: { samplingType: 'fixed', percentage: 100 }
    httpCorrelationProtocol: 'W3C'
    verbosity: 'information'
  }
}

output gatewayUrl string = apim.properties.gatewayUrl
output publicIps array = apim.properties.publicIPAddresses ?? []
