#!/usr/bin/env bash
# README "8. Sonuçlar" bölümündeki ölçümleri Log Analytics'ten çeker.
# Kullanım: KAYNAK_GRUBU=rg-gozlemlenebilirlik ./scripts/sonuclari_olc.sh [SAAT]
#   SAAT: kaç saat geriye bakılacağı (varsayılan 2)
set -euo pipefail
G="${KAYNAK_GRUBU:-rg-gozlemlenebilirlik}"
SAAT="${1:-2}"
WS_ADI=$(az monitor log-analytics workspace list -g "$G" --query "[0].name" -o tsv)
WS=$(az monitor log-analytics workspace show -g "$G" -n "$WS_ADI" --query customerId -o tsv)
sorgu() { echo; echo "== $1"; az monitor log-analytics query -w "$WS" --analytics-query "$2" -o table; }

sorgu "Servis bazında istek, hata %, ortalama ve P95 (ms)" "
AppRequests | where TimeGenerated > ago(${SAAT}h)
| summarize Istek=count(), HataYuzde=round(100.0*countif(Success==false)/count(),2),
            Ort=round(avg(DurationMs),1), P95=round(percentile(DurationMs,95),1) by AppRoleName"

sorgu "5 dakikalık dilimlerde siparis-api hata oranı (patlamayı görmek için)" "
AppRequests | where TimeGenerated > ago(${SAAT}h) and AppRoleName=='siparis-api'
| summarize Istek=count(), HataYuzde=round(100.0*countif(Success==false)/count(),1) by bin(TimeGenerated,5m)
| order by TimeGenerated asc"

sorgu "Uçtan uca iz: 3 servisi birlikte içeren işlem sayısı" "
AppRequests | where TimeGenerated > ago(${SAAT}h)
| summarize Servis=dcount(AppRoleName) by OperationId
| summarize Toplam=count(), UcServisli=countif(Servis==3)"

sorgu "Log Analytics alım hacmi (MB, tablo bazında)" "
Usage | where TimeGenerated > ago(${SAAT}h) and IsBillable
| summarize MB=round(sum(Quantity),2) by DataType | order by MB desc"

echo; echo "== Tetiklenen uyarılar"
az rest --method get --url "https://management.azure.com/subscriptions/$(az account show --query id -o tsv)/providers/Microsoft.AlertsManagement/alerts?api-version=2019-05-05-preview&timeRange=1d" \
  --query "value[].{kural:properties.essentials.alertRule, durum:properties.essentials.monitorCondition, baslangic:properties.essentials.startDateTime}" -o table | sed 's#/subscriptions/.*/##'
