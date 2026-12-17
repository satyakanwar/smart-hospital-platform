using '../main.bicep'

param env = 'dev'
param location = 'centralindia'
param imageTag = readEnvironmentVariable('IMAGE_TAG', 'latest')
param alertEmail = readEnvironmentVariable('ALERT_EMAIL', 'oncall@citycare-demo.in')
param publisherEmail = readEnvironmentVariable('APIM_PUBLISHER_EMAIL', 'platform@citycare-demo.in')
// Supplied by the pipeline from a GitHub secret; never committed.
param postgresAdminPassword = readEnvironmentVariable('POSTGRES_ADMIN_PASSWORD')
param deployApps = bool(readEnvironmentVariable('DEPLOY_APPS', 'true'))
param apimSku = 'Developer'
param monthlyBudget = 300
