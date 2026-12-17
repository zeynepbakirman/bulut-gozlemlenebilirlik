#!/usr/bin/env bash
# =============================================================================
# Tüm sistemi Azure'a kurar. Önerilen ortam: Azure Cloud Shell (Bash)
#   (az CLI, Bicep ve zip hazır gelir; ayrıca kurulum gerekmez)
#
# Kullanım:
#   export ALARM_EPOSTA="ornek@ogrenci.edu.tr"
#   export ODEME_IMAJI="ghcr.io/<github-kullanici>/bulut-gozlemlenebilirlik/odeme-servisi:latest"
#   ./scripts/deploy.sh
#
# İsteğe bağlı: KAYNAK_GRUBU (vars. rg-gozlemlenebilirlik), KONUM (vars. austriaeast)
# =============================================================================
set -euo pipefail

: "${ALARM_EPOSTA:?ALARM_EPOSTA ortam değişkenini ayarlayın}"
: "${ODEME_IMAJI:?ODEME_IMAJI ortam değişkenini ayarlayın (GitHub Actions ile üretilen GHCR imajı)}"
KAYNAK_GRUBU="${KAYNAK_GRUBU:-rg-gozlemlenebilirlik}"
KONUM="${KONUM:-austriaeast}"

KOK="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
GECICI="$(mktemp -d)"
trap 'rm -rf "$GECICI"' EXIT

adim() { printf '\n\033[1;34m==> %s\033[0m\n' "$*"; }

adim "Abonelik kontrolü"
az account show --query "{abonelik:name, id:id}" -o table

adim "Gerekli kaynak sağlayıcıları kaydediliyor (ilk seferde birkaç dakika sürebilir)"
for ns in Microsoft.App Microsoft.Web Microsoft.OperationalInsights Microsoft.Insights \
          Microsoft.AlertsManagement Microsoft.Storage Microsoft.Consumption; do
  if [ "$(az provider show -n "$ns" --query registrationState -o tsv)" != "Registered" ]; then
    az provider register --namespace "$ns" >/dev/null
  fi
done
for ns in Microsoft.App Microsoft.Web Microsoft.OperationalInsights Microsoft.Insights; do
  until [ "$(az provider show -n "$ns" --query registrationState -o tsv)" = "Registered" ]; do sleep 10; done
done

adim "Kaynak grubu: $KAYNAK_GRUBU ($KONUM)"
az group create -n "$KAYNAK_GRUBU" -l "$KONUM" --tags proje=bulut-gozlemlenebilirlik -o none

adim "Altyapı Bicep ile dağıtılıyor (5-10 dk)"
az deployment group create \
  -g "$KAYNAK_GRUBU" -n gozlemlenebilirlik \
  -f "$KOK/infra/main.bicep" \
  -p alarmEposta="$ALARM_EPOSTA" odemeImaji="$ODEME_IMAJI" \
  -o none

cikti() { az deployment group show -g "$KAYNAK_GRUBU" -n gozlemlenebilirlik --query "properties.outputs.$1.value" -o tsv; }
WEB_APP="$(cikti webAppAdi)"
WEB_URL="$(cikti webAppUrl)"
FONKSIYON="$(cikti fonksiyonAdi)"
ODEME_URL="$(cikti containerAppUrl)"

adim "stok-fonksiyonu kodu yükleniyor ($FONKSIYON)"
# Flex Consumption için Azure Functions Core Tools (Cloud Shell'de hazır) ile uzaktan derleme
for deneme in 1 2 3 4 5; do
  if (cd "$KOK/services/stok-fonksiyonu" && func azure functionapp publish "$FONKSIYON" --python); then
    break
  fi
  echo "Yükleme başarısız (deneme $deneme/5), 60 sn sonra tekrar denenecek..."; sleep 60
done

adim "Fonksiyon anahtarı siparis-api ayarlarına ekleniyor"
FONKSIYON_ANAHTARI=""
for deneme in 1 2 3 4 5 6; do
  FONKSIYON_ANAHTARI="$(az functionapp keys list -g "$KAYNAK_GRUBU" -n "$FONKSIYON" --query functionKeys.default -o tsv 2>/dev/null || true)"
  [ -n "$FONKSIYON_ANAHTARI" ] && break
  sleep 20
done
[ -n "$FONKSIYON_ANAHTARI" ] || { echo "Fonksiyon anahtarı alınamadı"; exit 1; }
az webapp config appsettings set -g "$KAYNAK_GRUBU" -n "$WEB_APP" \
  --settings STOK_FONKSIYON_ANAHTARI="$FONKSIYON_ANAHTARI" -o none

adim "siparis-api kodu yükleniyor ($WEB_APP)"
(cd "$KOK/services/siparis-api" && zip -qr "$GECICI/api.zip" . -x '.venv/*' '__pycache__/*' 'tests/*')
# F1 planında Oryx derlemesi + ilk açılış birkaç dakika sürebiliyor; senkron
# yükleme Kudu tarafında HTTP 502 ile kopabildiği için async yükleyip
# /saglik yanıt verene kadar bekliyoruz.
az webapp deploy -g "$KAYNAK_GRUBU" -n "$WEB_APP" --src-path "$GECICI/api.zip" --type zip --async true -o none || true
for i in $(seq 1 40); do
  kod=$(curl -s -o /dev/null -w '%{http_code}' -m 60 "$WEB_URL/saglik" || true)
  [ "$kod" = "200" ] && break
  echo "  web uygulaması henüz hazır değil (HTTP $kod), bekleniyor... ($i/40)"; sleep 20
done

adim "Duman testi"
curl -fsS "$ODEME_URL/saglik" && echo
curl -fsS "$WEB_URL/saglik" && echo
curl -fsS -X POST "$WEB_URL/api/siparis" -H 'Content-Type: application/json' -d '{"urun_id":"kitap-001","adet":1}' && echo

cat <<EOF

Kurulum tamamlandı.
  Web arayüzü (siparis-api) : $WEB_URL
  Ödeme servisi (konteyner) : $ODEME_URL
  Stok fonksiyonu           : $(cikti fonksiyonUrl)
  Application Insights      : $(cikti appInsightsAdi)
  Log Analytics             : $(cikti calismaAlaniAdi)

Trafik ve hata artışı üretmek için:
  python3 scripts/trafik_uretici.py --url $WEB_URL --senaryo demo
EOF
