@description('Azure region for the deployment.')
param location string = resourceGroup().location

@description('Prefix for the Log Analytics workspace, Container Apps environment, and container app.')
param namePrefix string = 'trip-planner'

@description('Full GHCR image reference, for example ghcr.io/owner/trip-planner:0.1.0.')
param image string

@description('GitHub username that owns the GHCR package.')
param ghcrUsername string

@description('GitHub PAT with read:packages access to pull the image.')
@secure()
param ghcrPat string

@description('Azure OpenAI endpoint, for example https://my-resource.openai.azure.com.')
param azureOpenAIEndpoint string

@description('Azure OpenAI Global Standard deployment name for the gpt-6-luna model.')
param azureOpenAIDeployment string = 'gpt-6-luna'

@description('Azure OpenAI API version; preview is required for the Responses API.')
param azureOpenAIApiVersion string = 'preview'

@description('Resource group containing the Azure OpenAI resource.')
param azureOpenAIResourceGroup string

@description('Azure OpenAI account name.')
param azureOpenAIAccountName string

@description('Assign Cognitive Services OpenAI User to the container app system identity.')
param assignOpenAIRole bool = true

@description('Optional OTLP collector endpoint. Leave empty to use Container Apps logs only.')
param otlpEndpoint string = ''

@description('Optional allow-list of client IP ranges. Empty means public ingress.')
param allowedIpRanges string[] = []

@description('Capture prompts, completions, and tool payloads in Application Insights.')
param captureSensitiveTelemetry bool = true

var logAnalyticsName = '${namePrefix}-logs'
var applicationInsightsName = '${namePrefix}-ai'
var environmentName = '${namePrefix}-env'
var containerAppName = '${namePrefix}-app'

resource logAnalytics 'Microsoft.OperationalInsights/workspaces@2023-09-01' = {
  name: logAnalyticsName
  location: location
  properties: {
    sku: {
      name: 'PerGB2018'
    }
    retentionInDays: 30
  }
}

resource applicationInsights 'Microsoft.Insights/components@2020-02-02' = {
  name: applicationInsightsName
  location: location
  kind: 'web'
  properties: {
    Application_Type: 'web'
    WorkspaceResourceId: logAnalytics.id
  }
}

resource environment 'Microsoft.App/managedEnvironments@2024-03-01' = {
  name: environmentName
  location: location
  properties: {
    appLogsConfiguration: {
      destination: 'log-analytics'
      logAnalyticsConfiguration: {
        customerId: logAnalytics.properties.customerId
        sharedKey: logAnalytics.listKeys().primarySharedKey
      }
    }
  }
}

resource app 'Microsoft.App/containerApps@2024-03-01' = {
  name: containerAppName
  location: location
  identity: {
    type: 'SystemAssigned'
  }
  properties: {
    managedEnvironmentId: environment.id
    configuration: {
      activeRevisionsMode: 'Single'
      ingress: {
        external: true
        targetPort: 8000
        transport: 'auto'
        allowInsecure: false
        ipSecurityRestrictions: [for (range, index) in allowedIpRanges: {
          name: 'allow-${index}'
          ipAddressRange: range
          action: 'Allow'
          description: 'Allowed client IP range'
        }]
      }
      secrets: [
        {
          name: 'ghcr-pat'
          value: ghcrPat
        }
        {
          name: 'appinsights-connection-string'
          value: applicationInsights.properties.ConnectionString
        }
      ]
      registries: [
        {
          server: 'ghcr.io'
          username: ghcrUsername
          passwordSecretRef: 'ghcr-pat'
        }
      ]
    }
    template: {
      containers: [
        {
          name: 'trip-planner'
          image: image
          resources: {
            cpu: json('0.5')
            memory: '1Gi'
          }
          env: [
            {
              name: 'AZURE_OPENAI_ENDPOINT'
              value: azureOpenAIEndpoint
            }
            {
              name: 'AZURE_OPENAI_DEPLOYMENT'
              value: azureOpenAIDeployment
            }
            {
              name: 'AZURE_OPENAI_API_VERSION'
              value: azureOpenAIApiVersion
            }
            {
              name: 'APPLICATIONINSIGHTS_CONNECTION_STRING'
              secretRef: 'appinsights-connection-string'
            }
            {
              name: 'ENABLE_SENSITIVE_DATA'
              value: string(captureSensitiveTelemetry)
            }
            {
              name: 'OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT'
              value: captureSensitiveTelemetry ? 'SPAN_AND_EVENT' : ''
            }
            {
              name: 'OTEL_SEMCONV_STABILITY_OPT_IN'
              value: 'gen_ai_latest_experimental'
            }
            {
              name: 'AZURE_EXPERIMENTAL_ENABLE_GENAI_TRACING'
              value: 'true'
            }
            {
              name: 'TRIP_PLANNER_OFFLINE'
              value: '0'
            }
            {
              name: 'MOCK_FAILURE_RATE'
              value: '0'
            }
            {
              name: 'MOCK_LATENCY_MS'
              value: '0'
            }
            {
              name: 'MAX_SESSIONS'
              value: '50'
            }
            {
              name: 'SESSION_TTL_SECONDS'
              value: '3600'
            }
            {
              name: 'RATE_LIMIT_PER_MINUTE'
              value: '60'
            }
            {
              name: 'MAX_USD_PER_SESSION'
              value: '0.30'
            }
            {
              name: 'ENABLE_CONSOLE_EXPORTERS'
              value: 'false'
            }
            {
              name: 'OTEL_SERVICE_NAME'
              value: 'trip-planner'
            }
            {
              name: 'OTEL_EXPORTER_OTLP_ENDPOINT'
              value: otlpEndpoint
            }
            {
              name: 'OTEL_EXPORTER_OTLP_PROTOCOL'
              value: 'http/protobuf'
            }
          ]
          probes: [
            {
              type: 'Startup'
              httpGet: {
                path: '/api/health'
                port: 8000
                scheme: 'HTTP'
              }
              initialDelaySeconds: 5
              periodSeconds: 5
              timeoutSeconds: 3
              failureThreshold: 10
              successThreshold: 1
            }
            {
              type: 'Readiness'
              httpGet: {
                path: '/api/health'
                port: 8000
                scheme: 'HTTP'
              }
              initialDelaySeconds: 5
              periodSeconds: 10
              timeoutSeconds: 3
              failureThreshold: 3
              successThreshold: 1
            }
            {
              type: 'Liveness'
              httpGet: {
                path: '/api/health'
                port: 8000
                scheme: 'HTTP'
              }
              initialDelaySeconds: 15
              periodSeconds: 30
              timeoutSeconds: 3
              failureThreshold: 3
              successThreshold: 1
            }
          ]
        }
      ]
      scale: {
        minReplicas: 0
        maxReplicas: 1
      }
    }
  }
}

module openAIRoleAssignment './openai-role.bicep' = if (assignOpenAIRole) {
  name: 'openai-role-assignment'
  scope: resourceGroup(azureOpenAIResourceGroup)
  params: {
    openAIAccountName: azureOpenAIAccountName
    principalId: app.identity.principalId
  }
}

output containerAppName string = app.name
output applicationInsightsName string = applicationInsights.name
output fqdn string = app.properties.configuration.ingress.fqdn
output systemAssignedPrincipalId string = app.identity.principalId
