// =============================================================================
// Uyarı (alert) kuralları ve bildirim grubu (Action Group)
//
//  A) Akıllı Algılama - Failure Anomalies (Application Insights, ML tabanlı)
//  B) KQL anomali uyarısı  - series_decompose_anomalies ile hata sayısındaki
//     anormal artışı yakalar (Log Analytics, hemen çalışır)
//  C) Dinamik eşikli metrik uyarısı - Azure Monitor'un makine öğrenmesi ile
//     öğrendiği eşik (requests/failed metriği)
//  D) Yedek statik eşik uyarısı - 5 dakikada hata oranı > %20
// =============================================================================

param location string
param onek string
param alarmEposta string
param appInsightsId string
param calismaAlaniId string
param etiketler object

resource bildirimGrubu 'Microsoft.Insights/actionGroups@2023-01-01' = {
  name: 'ag-${onek}-uyari'
  location: 'global'
  tags: etiketler
  properties: {
    groupShortName: 'gozlemuyari' // en fazla 12 karakter
    enabled: true
    emailReceivers: [
      {
        name: 'ogrenci-eposta'
        emailAddress: alarmEposta
        useCommonAlertSchema: true
      }
    ]
  }
}

// ---- A) Application Insights Akıllı Algılama: Failure Anomalies ----
resource akilliAlgilama 'Microsoft.AlertsManagement/smartDetectorAlertRules@2021-04-01' = {
  name: 'hata-anomalileri-akilli-algilama-${onek}'
  location: 'global'
  tags: etiketler
  properties: {
    description: 'Application Insights başarısız istek oranında olağan dışı artışı ML ile tespit eder.'
    state: 'Enabled'
    severity: 'Sev2'
    frequency: 'PT1M'
    detector: { id: 'FailureAnomaliesDetector' }
    scope: [appInsightsId]
    actionGroups: { groupIds: [bildirimGrubu.id] }
  }
}

// ---- B) KQL tabanlı anomali uyarısı ----
var anomaliSorgusu = '''
// Son 3 saatteki başarısız istek sayısından 5 dakikalık zaman serisi üret,
// her servis için ayrı ayrı anomali puanı hesapla ve son 15 dakikadaki
// pozitif (artış yönlü) anomalileri döndür.
let enAzHata = 5;
AppRequests
| where TimeGenerated > ago(3h)
| make-series Hatali = countif(Success == false), Toplam = count() default = 0
    on TimeGenerated from ago(3h) to now() step 5m by AppRoleName
| extend (Anomali, Skor, Beklenen) = series_decompose_anomalies(Hatali, 2.5, -1, 'linefit')
| mv-expand TimeGenerated to typeof(datetime), Hatali to typeof(long), Toplam to typeof(long),
            Anomali to typeof(int), Skor to typeof(double), Beklenen to typeof(double)
| where TimeGenerated > ago(15m) and Anomali == 1 and Hatali >= enAzHata
| project TimeGenerated, AppRoleName, Hatali, Toplam, Beklenen = round(Beklenen, 1), Skor = round(Skor, 2)
'''

resource kqlAnomaliUyarisi 'Microsoft.Insights/scheduledQueryRules@2023-03-15-preview' = {
  name: 'hata-artisi-anomalisi-kql-${onek}'
  location: location
  tags: etiketler
  kind: 'LogAlert'
  properties: {
    displayName: 'Hata Artışı Anomalisi (KQL series_decompose_anomalies)'
    description: 'Servis başına başarısız istek sayısında istatistiksel anomali tespit edildiğinde tetiklenir.'
    severity: 1
    enabled: true
    evaluationFrequency: 'PT5M'
    windowSize: 'PT3H'
    scopes: [calismaAlaniId]
    criteria: {
      allOf: [
        {
          query: anomaliSorgusu
          timeAggregation: 'Count'
          dimensions: [
            { name: 'AppRoleName', operator: 'Include', values: ['*'] }
          ]
          operator: 'GreaterThan'
          threshold: 0
          failingPeriods: { numberOfEvaluationPeriods: 1, minFailingPeriodsToAlert: 1 }
        }
      ]
    }
    autoMitigate: true
    actions: {
      actionGroups: [bildirimGrubu.id]
      customProperties: { kaynak: 'KQL anomali tespiti' }
    }
  }
}

// ---- C) Dinamik eşikli (ML) metrik uyarısı ----
resource dinamikEsikUyarisi 'Microsoft.Insights/metricAlerts@2018-03-01' = {
  name: 'basarisiz-istek-dinamik-esik-${onek}'
  location: 'global'
  tags: etiketler
  properties: {
    description: 'Başarısız istek sayısı, Azure Monitor\'ün geçmiş veriden öğrendiği dinamik eşiği aştığında tetiklenir.'
    severity: 2
    enabled: true
    scopes: [appInsightsId]
    evaluationFrequency: 'PT5M'
    windowSize: 'PT5M'
    criteria: {
      'odata.type': 'Microsoft.Azure.Monitor.MultipleResourceMultipleMetricCriteria'
      allOf: [
        {
          criterionType: 'DynamicThresholdCriterion'
          name: 'basarisiz-istekler'
          metricNamespace: 'microsoft.insights/components'
          metricName: 'requests/failed'
          timeAggregation: 'Count'
          operator: 'GreaterThan'
          alertSensitivity: 'Medium'
          failingPeriods: { numberOfEvaluationPeriods: 2, minFailingPeriodsToAlert: 2 }
        }
      ]
    }
    autoMitigate: true
    actions: [{ actionGroupId: bildirimGrubu.id }]
  }
}

// ---- D) Yedek statik eşik: hata oranı > %20 (en az 20 istek) ----
resource statikEsikUyarisi 'Microsoft.Insights/scheduledQueryRules@2023-03-15-preview' = {
  name: 'yuksek-hata-orani-esik-${onek}'
  location: location
  tags: etiketler
  kind: 'LogAlert'
  properties: {
    displayName: 'Yüksek Hata Oranı (> %20, 5 dk)'
    description: 'Anomali modelleri henüz öğrenme aşamasındayken bile hata patlamasını yakalayan yedek kural.'
    severity: 2
    enabled: true
    evaluationFrequency: 'PT5M'
    windowSize: 'PT5M'
    scopes: [calismaAlaniId]
    criteria: {
      allOf: [
        {
          query: '''
AppRequests
| summarize Toplam = count(), Hatali = countif(Success == false) by AppRoleName
| where Toplam >= 20
| extend HataOraniYuzde = round(100.0 * Hatali / Toplam, 1)
| where HataOraniYuzde > 20
'''
          timeAggregation: 'Count'
          dimensions: [
            { name: 'AppRoleName', operator: 'Include', values: ['*'] }
          ]
          operator: 'GreaterThan'
          threshold: 0
          failingPeriods: { numberOfEvaluationPeriods: 1, minFailingPeriodsToAlert: 1 }
        }
      ]
    }
    autoMitigate: true
    actions: {
      actionGroups: [bildirimGrubu.id]
      customProperties: { kaynak: 'Statik eşik' }
    }
  }
}

output bildirimGrubuId string = bildirimGrubu.id
