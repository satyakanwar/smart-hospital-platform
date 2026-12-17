using '../main.bicep'

param env = 'dev'
param location = readEnvironmentVariable('AZURE_LOCATION', 'centralindia')
param openAiLocation = readEnvironmentVariable('AZURE_OPENAI_LOCATION', 'eastus2')
param imageTag = readEnvironmentVariable('IMAGE_TAG', 'latest')
param alertEmail = readEnvironmentVariable('ALERT_EMAIL', 'oncall@citycare-demo.in')
param publisherEmail = readEnvironmentVariable('APIM_PUBLISHER_EMAIL', 'platform@citycare-demo.in')
// Supplied by the pipeline from a GitHub secret; never committed.
param postgresAdminPassword = readEnvironmentVariable('POSTGRES_ADMIN_PASSWORD')
param deployApps = bool(readEnvironmentVariable('DEPLOY_APPS', 'true'))
param apimSku = 'Developer'
param monthlyBudget = 300
param deployerPrincipalId = readEnvironmentVariable('DEPLOYER_PRINCIPAL_ID', '')
param deployerPrincipalType = readEnvironmentVariable('DEPLOYER_PRINCIPAL_TYPE', 'User')
param enableApim = bool(readEnvironmentVariable('ENABLE_APIM', 'true'))
param enableServiceBus = bool(readEnvironmentVariable('ENABLE_SERVICEBUS', 'true'))
// Azure OpenAI: reuse an existing account (AZURE_OPENAI_ACCOUNT) or create one; models and quota are configurable.
param openAiAccountName = readEnvironmentVariable('AZURE_OPENAI_ACCOUNT', '')
param chatModel = readEnvironmentVariable('AZURE_OPENAI_CHAT_MODEL', 'gpt-5-mini')
param chatModelVersion = readEnvironmentVariable('AZURE_OPENAI_CHAT_VERSION', '2025-08-07')
param chatDeploymentName = readEnvironmentVariable('AZURE_OPENAI_CHAT_DEPLOYMENT', readEnvironmentVariable('AZURE_OPENAI_CHAT_MODEL', 'gpt-5-mini'))
param embedModel = readEnvironmentVariable('AZURE_OPENAI_EMBED_MODEL', 'text-embedding-3-small')
param embedModelVersion = readEnvironmentVariable('AZURE_OPENAI_EMBED_VERSION', '1')
param embedDeploymentName = readEnvironmentVariable('AZURE_OPENAI_EMBED_DEPLOYMENT', readEnvironmentVariable('AZURE_OPENAI_EMBED_MODEL', 'text-embedding-3-small'))
param openAiSku = readEnvironmentVariable('AZURE_OPENAI_SKU', 'GlobalStandard')
param chatCapacity = int(readEnvironmentVariable('AZURE_OPENAI_CHAT_CAPACITY', '30'))
param embedCapacity = int(readEnvironmentVariable('AZURE_OPENAI_EMBED_CAPACITY', '30'))
