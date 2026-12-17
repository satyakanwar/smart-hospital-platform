@description('Alert rules (case study 7.7) and SLO burn-rate alerts. Severity 0-1 pages on-call; 2-3 notify.')
param location string
param prefix string
param appInsightsId string
param workspaceId string
param actionGroupId string
@description('Empty when Service Bus is not deployed')
param serviceBusId string = ''
param postgresId string
param openAiId string
@description('Public health URL probed by the availability test; empty skips the test.')
param gatewayHealthUrl string = ''

var runbook = 'https://github.com/citycare/smart-hospital/blob/main/docs/runbook.md'

// --- log-query (scheduled query) alerts ---------------------------------------------------------
var logAlerts = [
  { name: 'service-5xx-rate', sev: 1, window: 'PT5M', desc: 'Any service: 5xx rate above 5% for 5 minutes (RB-01)'
    query: 'AppRequests | where toint(ResultCode) >= 500 or Success == false | summarize failed = count() by AppRoleName | join kind=inner (AppRequests | summarize total = count() by AppRoleName) on AppRoleName | where total > 20 and 100.0 * failed / total > 5' }
  { name: 'appointment-latency', sev: 2, window: 'PT10M', desc: 'Appointment booking p95 above 800 ms for 10 minutes (RB-02)'
    query: 'AppRequests | where AppRoleName == "appointment-service" and Name has "POST /v1/appointments" | summarize p95 = percentile(DurationMs, 95) | where p95 > 800' }
  { name: 'critical-lab-unacknowledged', sev: 0, window: 'PT15M', desc: 'Critical lab result not acknowledged within 15 minutes (RB-03)'
    query: 'AppTraces | where Message == "lab.critical.late" | summarize count() | where count_ > 0' }
  { name: 'dead-letter-growth', sev: 1, window: 'PT15M', desc: 'Dead-lettered events above zero in the window (RB-04)'
    query: 'AppMetrics | where Name == "sh.events.dead_lettered" | summarize dead = sum(Sum) | where dead > 0' }
  { name: 'outbox-backlog', sev: 2, window: 'PT10M', desc: 'Outbox backlog above 100 messages for 10 minutes (RB-05)'
    query: 'AppMetrics | where Name == "sh.outbox.backlog" | summarize backlog = max(Max) by service = tostring(Properties.service) | where backlog > 100' }
  { name: 'agent-failures', sev: 2, window: 'PT15M', desc: 'Agent failure rate above 10% for 15 minutes (RB-06)'
    query: 'AppMetrics | where Name == "sh.agent.runs" | summarize failed = sumif(Sum, tostring(Properties.status) == "failed"), total = sum(Sum) | where total > 10 and 100.0 * failed / total > 10' }
  { name: 'llm-throttling', sev: 2, window: 'PT10M', desc: 'Azure OpenAI 429 or timeout errors above 10 in 10 minutes (RB-07)'
    query: 'AppMetrics | where Name == "sh.llm.errors" | summarize errors = sum(Sum) | where errors > 10' }
  { name: 'auth-failure-spike', sev: 1, window: 'PT5M', desc: 'More than 30 failed logins or token errors in 5 minutes (RB-08)'
    query: 'AppMetrics | where Name == "sh.auth.failures" | summarize failures = sum(Sum) | where failures > 30' }
  { name: 'forbidden-access-spike', sev: 1, window: 'PT15M', desc: 'One role generating more than 20 denied patient-scope attempts (RB-08)'
    query: 'AppTraces | where Message == "access.denied" | summarize attempts = count() by role = tostring(Properties.user_role), actor = tostring(Properties.actor_ref) | where attempts > 20' }
  { name: 'approval-queue-age', sev: 3, window: 'PT30M', desc: 'Human approval requests waiting longer than 30 minutes (RB-06)'
    query: 'AppMetrics | where Name == "sh.agent.approvals_pending_age_s" | summarize oldest = max(Max) | where oldest > 1800' }
  { name: 'bed-occupancy-high', sev: 3, window: 'PT15M', desc: 'Ward occupancy above 95% (operations notice)'
    query: 'AppMetrics | where Name == "sh.beds.occupancy_ratio" | summarize occ = max(Max) by ward = tostring(Properties.ward) | where occ > 0.95' }
  { name: 'container-restarts', sev: 2, window: 'PT15M', desc: 'A container app restarted more than 3 times in 15 minutes (RB-01)'
    query: 'ContainerAppSystemLogs_CL | where Reason_s in ("ContainerRestart", "BackOff") | summarize restarts = count() by ContainerAppName_s | where restarts > 3' }
  // SLO burn rate (multi-window): 14.4x budget burn over 1h for 99.5% availability = 7.2% errors.
  { name: 'slo-availability-fast-burn', sev: 1, window: 'PT1H', desc: 'Availability SLO 99.5%: error budget burning 14x faster than allowed (1 h window)'
    query: 'AppRequests | where AppRoleName == "api-gateway" | summarize total = count(), failed = countif(toint(ResultCode) >= 500) | where total > 100 and 100.0 * failed / total > 7.2' }
]

resource scheduled 'Microsoft.Insights/scheduledQueryRules@2023-03-15-preview' = [for a in logAlerts: {
  name: 'sq-${prefix}-${a.name}'
  location: location
  properties: {
    displayName: 'CityCare: ${a.desc}'
    description: '${a.desc}. Runbook: ${runbook}'
    severity: a.sev
    enabled: true
    evaluationFrequency: a.window == 'PT1H' ? 'PT5M' : 'PT5M'
    windowSize: a.window
    scopes: [ workspaceId ]
    criteria: {
      allOf: [ {
        query: a.query
        timeAggregation: 'Count'
        operator: 'GreaterThan'
        threshold: 0
        failingPeriods: { numberOfEvaluationPeriods: 1, minFailingPeriodsToAlert: 1 }
      } ]
    }
    autoMitigate: true
    actions: { actionGroups: [ actionGroupId ], customProperties: { runbook: runbook, platform: 'citycare-smart-hospital' } }
  }
}]

// --- platform metric alerts ----------------------------------------------------------------------
resource sbDeadLetters 'Microsoft.Insights/metricAlerts@2018-03-01' = if (!empty(serviceBusId)) {
  name: 'ma-${prefix}-servicebus-deadletters'
  location: 'global'
  properties: {
    description: 'Service Bus dead-letter count above 0 (RB-04)'
    severity: 1
    enabled: true
    scopes: [ serviceBusId ]
    evaluationFrequency: 'PT5M'
    windowSize: 'PT15M'
    criteria: {
      'odata.type': 'Microsoft.Azure.Monitor.SingleResourceMultipleMetricCriteria'
      allOf: [ { criterionType: 'StaticThresholdCriterion', name: 'dlq', metricName: 'DeadletteredMessages', operator: 'GreaterThan', threshold: 0, timeAggregation: 'Maximum' } ]
    }
    actions: [ { actionGroupId: actionGroupId } ]
  }
}

resource pgCpu 'Microsoft.Insights/metricAlerts@2018-03-01' = {
  name: 'ma-${prefix}-postgres-cpu'
  location: 'global'
  properties: {
    description: 'PostgreSQL CPU above 80% for 15 minutes (RB-09)'
    severity: 2
    enabled: true
    scopes: [ postgresId ]
    evaluationFrequency: 'PT5M'
    windowSize: 'PT15M'
    criteria: {
      'odata.type': 'Microsoft.Azure.Monitor.SingleResourceMultipleMetricCriteria'
      allOf: [ { criterionType: 'StaticThresholdCriterion', name: 'cpu', metricName: 'cpu_percent', operator: 'GreaterThan', threshold: 80, timeAggregation: 'Average' } ]
    }
    actions: [ { actionGroupId: actionGroupId } ]
  }
}

resource pgConnections 'Microsoft.Insights/metricAlerts@2018-03-01' = {
  name: 'ma-${prefix}-postgres-connections'
  location: 'global'
  properties: {
    description: 'PostgreSQL failed connections above 10 in 5 minutes (RB-09)'
    severity: 1
    enabled: true
    scopes: [ postgresId ]
    evaluationFrequency: 'PT1M'
    windowSize: 'PT5M'
    criteria: {
      'odata.type': 'Microsoft.Azure.Monitor.SingleResourceMultipleMetricCriteria'
      allOf: [ { criterionType: 'StaticThresholdCriterion', name: 'failed', metricName: 'connections_failed', operator: 'GreaterThan', threshold: 10, timeAggregation: 'Total' } ]
    }
    actions: [ { actionGroupId: actionGroupId } ]
  }
}

resource aoaiThrottle 'Microsoft.Insights/metricAlerts@2018-03-01' = {
  name: 'ma-${prefix}-openai-429'
  location: 'global'
  properties: {
    description: 'Azure OpenAI throttled requests (HTTP 429) above 5 in 5 minutes (RB-07)'
    severity: 2
    enabled: true
    scopes: [ openAiId ]
    evaluationFrequency: 'PT1M'
    windowSize: 'PT5M'
    criteria: {
      'odata.type': 'Microsoft.Azure.Monitor.SingleResourceMultipleMetricCriteria'
      allOf: [ {
        criterionType: 'StaticThresholdCriterion', name: 'throttle', metricName: 'AzureOpenAIRequests', operator: 'GreaterThan', threshold: 5, timeAggregation: 'Total'
        dimensions: [ { name: 'StatusCode', operator: 'Include', values: [ '429' ] } ]
      } ]
    }
    actions: [ { actionGroupId: actionGroupId } ]
  }
}

// --- availability test against the gateway -------------------------------------------------------
resource webtest 'Microsoft.Insights/webtests@2022-06-15' = if (!empty(gatewayHealthUrl)) {
  name: 'wt-${prefix}-gateway'
  location: location
  kind: 'standard'
  tags: { 'hidden-link:${appInsightsId}': 'Resource' }
  properties: {
    SyntheticMonitorId: 'wt-${prefix}-gateway'
    Name: 'Gateway health'
    Kind: 'standard'
    Enabled: true
    Frequency: 300
    Timeout: 30
    RetryEnabled: true
    Locations: [ { Id: 'apac-in-pune-azr' }, { Id: 'apac-sg-sin-azr' }, { Id: 'emea-nl-ams-azr' } ]
    Request: { RequestUrl: gatewayHealthUrl, HttpVerb: 'GET', ParseDependentRequests: false }
    ValidationRules: { ExpectedHttpStatusCode: 200, SSLCheck: true, SSLCertRemainingLifetimeCheck: 7 }
  }
}

resource availabilityAlert 'Microsoft.Insights/metricAlerts@2018-03-01' = if (!empty(gatewayHealthUrl)) {
  name: 'ma-${prefix}-gateway-availability'
  location: 'global'
  properties: {
    description: 'Gateway health failing from 2 or more locations (RB-01)'
    severity: 0
    enabled: true
    scopes: [ webtest.id, appInsightsId ]
    evaluationFrequency: 'PT1M'
    windowSize: 'PT5M'
    criteria: {
      'odata.type': 'Microsoft.Azure.Monitor.WebtestLocationAvailabilityCriteria'
      webTestId: webtest.id
      componentId: appInsightsId
      failedLocationCount: 2
    }
    actions: [ { actionGroupId: actionGroupId } ]
  }
}
