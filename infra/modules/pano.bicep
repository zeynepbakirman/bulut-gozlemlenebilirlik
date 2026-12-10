// =============================================================================
// Azure Monitor Workbook: hata oranı, gecikme, kaynak kullanımı, anomali,
// bağımlılıklar, loglar ve log maliyeti tek panoda.
// İçerik pano.json dosyasından okunur; çalışma alanı kimliği dağıtımda eklenir.
// =============================================================================

param location string
param calismaAlaniId string
param etiketler object

var panoIcerigi = replace(loadTextContent('pano.json'), '__CALISMA_ALANI_ID__', calismaAlaniId)

resource pano 'Microsoft.Insights/workbooks@2023-06-01' = {
  name: guid(resourceGroup().id, 'gozlemlenebilirlik-panosu')
  location: location
  tags: etiketler
  kind: 'shared'
  properties: {
    displayName: 'Merkezi Gözlemlenebilirlik Panosu'
    category: 'workbook'
    sourceId: calismaAlaniId
    serializedData: panoIcerigi
  }
}

output panoId string = pano.id
