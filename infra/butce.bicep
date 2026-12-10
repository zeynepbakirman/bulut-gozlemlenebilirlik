// =============================================================================
// Abonelik bütçesi ve bütçe uyarısı (maliyet sürprizlerine karşı)
// Kapsam: abonelik.  Dağıtım:
//   az deployment sub create -l <bolge> -f infra/butce.bicep -p alarmEposta=<eposta>
// Not: Azure for Students aboneliğinde bu işlem desteklenmezse bütçe portaldan
// (Cost Management > Budgets) oluşturulur; README'deki adımlara bakın.
// =============================================================================
targetScope = 'subscription'

@description('Aylık bütçe tutarı (abonelik para birimi, ör. USD).')
param aylikTutar int = 10

@description('Uyarı e-postası.')
param alarmEposta string

@description('Bütçe başlangıcı (ayın ilk günü olmalı).')
param baslangicTarihi string = '${utcNow('yyyy-MM')}-01'

resource butce 'Microsoft.Consumption/budgets@2023-11-01' = {
  name: 'butce-gozlemlenebilirlik'
  properties: {
    category: 'Cost'
    amount: aylikTutar
    timeGrain: 'Monthly'
    timePeriod: { startDate: baslangicTarihi }
    notifications: {
      Gercek_yuzde50: {
        enabled: true
        operator: 'GreaterThan'
        threshold: 50
        thresholdType: 'Actual'
        contactEmails: [alarmEposta]
      }
      Gercek_yuzde80: {
        enabled: true
        operator: 'GreaterThan'
        threshold: 80
        thresholdType: 'Actual'
        contactEmails: [alarmEposta]
      }
      Tahmini_yuzde100: {
        enabled: true
        operator: 'GreaterThan'
        threshold: 100
        thresholdType: 'Forecasted'
        contactEmails: [alarmEposta]
      }
    }
  }
}
