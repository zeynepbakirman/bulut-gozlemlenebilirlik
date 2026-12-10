// =============================================================================
// Bulut Tabanlı Merkezi Log ve Gözlemlenebilirlik Sistemi - Altyapı (IaC)
// Kapsam: kaynak grubu.  Dağıtım: scripts/deploy.sh
//
// Oluşturulan kaynaklar:
//   Gözlemlenebilirlik : Log Analytics çalışma alanı, Application Insights,
//                        Workbook (pano), Action Group, 4 uyarı kuralı
//   Uygulama           : App Service (F1, ücretsiz) + Web App   -> siparis-api
//                        Function App (Flex Consumption)         -> stok-fonksiyonu
//                        Container Apps ortamı + Container App   -> odeme-servisi
// =============================================================================

@description('Kaynakların konumu. Azure for Students aboneliğinin izin verdiği bir bölge olmalı.')
param location string = resourceGroup().location

@description('Kaynak adlarında kullanılacak kısa önek (küçük harf, 3-8 karakter).')
@minLength(3)
@maxLength(8)
param onek string = 'gozlem'

@description('Uyarı e-postalarının gönderileceği adres.')
param alarmEposta string

@description('odeme-servisi konteyner imajı (ör. ghcr.io/<kullanici>/<depo>/odeme-servisi:latest).')
param odemeImaji string

@description('Log Analytics etkileşimli saklama süresi (gün). 30 gün ücretsizdir.')
@minValue(30)
@maxValue(730)
param logSaklamaGun int = 30

@description('Maliyet güvenliği: günlük log alım üst sınırı (GB). Aşılırsa o gün yeni log alınmaz.')
param gunlukLogKotasiGb string = '0.5'

@description('Gerçekçi taban çizgisi için servislerdeki rastgele hata oranı (0.01 = %1).')
param temelHataOrani string = '0.01'

@description('App Service planı SKU. F1 ücretsizdir (günde 60 dk CPU kotası).')
@allowed(['F1', 'B1'])
param appServiceSku string = 'F1'

var ek = uniqueString(resourceGroup().id)
var etiketler = {
  proje: 'bulut-gozlemlenebilirlik'
  ortam: 'demo'
}

// -----------------------------------------------------------------------------
// 1) Merkezi log deposu: Log Analytics + Application Insights (workspace tabanlı)
// -----------------------------------------------------------------------------
resource calismaAlani 'Microsoft.OperationalInsights/workspaces@2023-09-01' = {
  name: 'log-${onek}-${ek}'
  location: location
  tags: etiketler
  properties: {
    sku: { name: 'PerGB2018' }
    retentionInDays: logSaklamaGun
    workspaceCapping: { dailyQuotaGb: json(gunlukLogKotasiGb) }
    features: { enableLogAccessUsingOnlyResourcePermissions: true }
  }
}

resource appInsights 'Microsoft.Insights/components@2020-02-02' = {
  name: 'appi-${onek}-${ek}'
  location: location
  tags: etiketler
  kind: 'web'
  properties: {
    Application_Type: 'web'
    WorkspaceResourceId: calismaAlani.id
    IngestionMode: 'LogAnalytics'
    RetentionInDays: logSaklamaGun
  }
}

// -----------------------------------------------------------------------------
// 2) odeme-servisi: Azure Container Apps (tüketim planı, 0'a ölçeklenir)
// -----------------------------------------------------------------------------
resource caOrtami 'Microsoft.App/managedEnvironments@2024-03-01' = {
  name: 'cae-${onek}-${ek}'
  location: location
  tags: etiketler
  properties: {
    // Konteynerin stdout/stderr logları ve sistem logları da aynı çalışma alanına gider
    appLogsConfiguration: {
      destination: 'log-analytics'
      logAnalyticsConfiguration: {
        customerId: calismaAlani.properties.customerId
        sharedKey: calismaAlani.listKeys().primarySharedKey
      }
    }
  }
}

resource odemeServisi 'Microsoft.App/containerApps@2024-03-01' = {
  name: 'ca-odeme-${ek}'
  location: location
  tags: etiketler
  properties: {
    managedEnvironmentId: caOrtami.id
    configuration: {
      activeRevisionsMode: 'Single'
      ingress: {
        external: true
        targetPort: 8080
        transport: 'auto'
        allowInsecure: false
      }
      secrets: [
        { name: 'appinsights-baglanti', value: appInsights.properties.ConnectionString }
      ]
    }
    template: {
      containers: [
        {
          name: 'odeme-servisi'
          image: odemeImaji
          resources: { cpu: json('0.25'), memory: '0.5Gi' }
          env: [
            { name: 'APPLICATIONINSIGHTS_CONNECTION_STRING', secretRef: 'appinsights-baglanti' }
            { name: 'OTEL_SERVICE_NAME', value: 'odeme-servisi' }
            { name: 'TEMEL_HATA_ORANI', value: temelHataOrani }
          ]
          probes: [
            {
              type: 'Liveness'
              httpGet: { path: '/saglik', port: 8080 }
              periodSeconds: 30
            }
          ]
        }
      ]
      scale: {
        minReplicas: 0
        maxReplicas: 3
        rules: [
          { name: 'http-olcekleme', http: { metadata: { concurrentRequests: '20' } } }
        ]
      }
    }
  }
}

// -----------------------------------------------------------------------------
// 3) stok-fonksiyonu: Azure Functions Flex Consumption (Python 3.12)
// -----------------------------------------------------------------------------
var dagitimKonteyneri = 'app-package'

resource depolama 'Microsoft.Storage/storageAccounts@2023-05-01' = {
  name: take('st${onek}${ek}', 24)
  location: location
  tags: etiketler
  kind: 'StorageV2'
  sku: { name: 'Standard_LRS' }
  properties: {
    minimumTlsVersion: 'TLS1_2'
    allowBlobPublicAccess: false
    allowSharedKeyAccess: false // Güvenlik: sadece Managed Identity ile erişim
    supportsHttpsTrafficOnly: true
  }
}

resource blobServisi 'Microsoft.Storage/storageAccounts/blobServices@2023-05-01' = {
  parent: depolama
  name: 'default'
}

resource paketKonteyneri 'Microsoft.Storage/storageAccounts/blobServices/containers@2023-05-01' = {
  parent: blobServisi
  name: dagitimKonteyneri
  properties: { publicAccess: 'None' }
}

resource fonksiyonPlani 'Microsoft.Web/serverfarms@2024-04-01' = {
  name: 'plan-func-${onek}-${ek}'
  location: location
  tags: etiketler
  kind: 'functionapp'
  sku: { tier: 'FlexConsumption', name: 'FC1' }
  properties: { reserved: true }
}

resource stokFonksiyonu 'Microsoft.Web/sites@2024-04-01' = {
  name: 'func-stok-${ek}'
  location: location
  tags: etiketler
  kind: 'functionapp,linux'
  identity: { type: 'SystemAssigned' }
  properties: {
    serverFarmId: fonksiyonPlani.id
    httpsOnly: true
    siteConfig: {
      minTlsVersion: '1.2'
      ftpsState: 'Disabled'
    }
    functionAppConfig: {
      deployment: {
        storage: {
          type: 'blobContainer'
          value: '${depolama.properties.primaryEndpoints.blob}${dagitimKonteyneri}'
          authentication: { type: 'SystemAssignedIdentity' }
        }
      }
      scaleAndConcurrency: {
        instanceMemoryMB: 2048
        maximumInstanceCount: 40
      }
      runtime: { name: 'python', version: '3.12' }
    }
  }
}

resource stokFonksiyonuAyarlari 'Microsoft.Web/sites/config@2024-04-01' = {
  parent: stokFonksiyonu
  name: 'appsettings'
  properties: {
    AzureWebJobsStorage__accountName: depolama.name
    AzureWebJobsStorage__credential: 'managedidentity'
    APPLICATIONINSIGHTS_CONNECTION_STRING: appInsights.properties.ConnectionString
    // Python çalışanının OpenTelemetry verisini doğrudan göndermesini sağlar
    PYTHON_APPLICATIONINSIGHTS_ENABLE_TELEMETRY: 'true'
    OTEL_SERVICE_NAME: 'stok-fonksiyonu'
  }
}

// Fonksiyonun yönetilen kimliğine depolama hesabı üzerinde yetki ver (anahtar kullanmadan)
var depolamaRolleri = [
  'b7e6dc6d-f1e8-4753-8033-0f276bb0955b' // Storage Blob Data Owner
  '974c5e8b-45b9-4653-ba55-5f855dd0fb88' // Storage Queue Data Contributor
  '0a9a7e1f-b9d0-4cc4-a60d-0319b160aaa3' // Storage Table Data Contributor
]

resource depolamaRolAtamalari 'Microsoft.Authorization/roleAssignments@2022-04-01' = [
  for rol in depolamaRolleri: {
    name: guid(depolama.id, stokFonksiyonu.id, rol)
    scope: depolama
    properties: {
      roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', rol)
      principalId: stokFonksiyonu.identity.principalId
      principalType: 'ServicePrincipal'
    }
  }
]

// -----------------------------------------------------------------------------
// 4) siparis-api: Azure App Service (Linux, Python 3.12)
// -----------------------------------------------------------------------------
resource webPlani 'Microsoft.Web/serverfarms@2024-04-01' = {
  name: 'plan-web-${onek}-${ek}'
  location: location
  tags: etiketler
  kind: 'linux'
  sku: { name: appServiceSku }
  properties: { reserved: true }
}

resource siparisApi 'Microsoft.Web/sites@2024-04-01' = {
  name: 'app-siparis-${ek}'
  location: location
  tags: etiketler
  kind: 'app,linux'
  properties: {
    serverFarmId: webPlani.id
    httpsOnly: true
    siteConfig: {
      linuxFxVersion: 'PYTHON|3.12'
      appCommandLine: 'gunicorn --workers 1 --worker-class uvicorn.workers.UvicornWorker --bind 0.0.0.0:8000 --timeout 120 app:app'
      minTlsVersion: '1.2'
      ftpsState: 'Disabled'
      healthCheckPath: '/saglik'
      alwaysOn: appServiceSku != 'F1' // F1'de Always On desteklenmez
    }
  }
}

resource siparisApiAyarlari 'Microsoft.Web/sites/config@2024-04-01' = {
  parent: siparisApi
  name: 'appsettings'
  properties: {
    SCM_DO_BUILD_DURING_DEPLOYMENT: 'true' // requirements.txt dağıtımda kurulur
    APPLICATIONINSIGHTS_CONNECTION_STRING: appInsights.properties.ConnectionString
    OTEL_SERVICE_NAME: 'siparis-api'
    STOK_FONKSIYON_URL: 'https://${stokFonksiyonu.properties.defaultHostName}/api/stok'
    ODEME_SERVIS_URL: 'https://${odemeServisi.properties.configuration.ingress.fqdn}/odeme'
    TEMEL_HATA_ORANI: temelHataOrani
    // STOK_FONKSIYON_ANAHTARI dağıtım betiği tarafından fonksiyon kodu yüklendikten sonra eklenir
  }
}

// Platform logları (HTTP erişim logları, konsol çıktısı) ve metrikler de merkezi çalışma alanına
resource siparisApiTanilama 'Microsoft.Insights/diagnosticSettings@2021-05-01-preview' = {
  name: 'merkezi-log'
  scope: siparisApi
  properties: {
    workspaceId: calismaAlani.id
    logs: [
      { category: 'AppServiceHTTPLogs', enabled: true }
      { category: 'AppServiceConsoleLogs', enabled: true }
      { category: 'AppServicePlatformLogs', enabled: true }
    ]
    metrics: [{ category: 'AllMetrics', enabled: true }]
  }
}

resource stokFonksiyonuTanilama 'Microsoft.Insights/diagnosticSettings@2021-05-01-preview' = {
  name: 'merkezi-log'
  scope: stokFonksiyonu
  properties: {
    workspaceId: calismaAlani.id
    logs: [{ category: 'FunctionAppLogs', enabled: true }]
    metrics: [{ category: 'AllMetrics', enabled: true }]
  }
}

// -----------------------------------------------------------------------------
// 5) Uyarılar ve pano
// -----------------------------------------------------------------------------
module uyarilar 'modules/uyarilar.bicep' = {
  name: 'uyarilar'
  params: {
    location: location
    onek: onek
    alarmEposta: alarmEposta
    appInsightsId: appInsights.id
    calismaAlaniId: calismaAlani.id
    etiketler: etiketler
  }
}

module pano 'modules/pano.bicep' = {
  name: 'pano'
  params: {
    location: location
    calismaAlaniId: calismaAlani.id
    etiketler: etiketler
  }
}

// -----------------------------------------------------------------------------
// Çıktılar (deploy.sh bunları okur)
// -----------------------------------------------------------------------------
output webAppAdi string = siparisApi.name
output webAppUrl string = 'https://${siparisApi.properties.defaultHostName}'
output fonksiyonAdi string = stokFonksiyonu.name
output fonksiyonUrl string = 'https://${stokFonksiyonu.properties.defaultHostName}/api/stok'
output containerAppAdi string = odemeServisi.name
output containerAppUrl string = 'https://${odemeServisi.properties.configuration.ingress.fqdn}'
output appInsightsAdi string = appInsights.name
output calismaAlaniAdi string = calismaAlani.name
output calismaAlaniKimligi string = calismaAlani.properties.customerId
output panoKimligi string = pano.outputs.panoId
