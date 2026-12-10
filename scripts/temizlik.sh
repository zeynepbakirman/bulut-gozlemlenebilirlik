#!/usr/bin/env bash
# =============================================================================
# Proje bitince TÜM bulut kaynaklarını siler (maliyet oluşmaması için).
# DİKKAT: Geri alınamaz. Loglar, panolar ve uyarılar da silinir.
# Kullanım: ./scripts/temizlik.sh   (KAYNAK_GRUBU vars. rg-gozlemlenebilirlik)
# =============================================================================
set -euo pipefail
KAYNAK_GRUBU="${KAYNAK_GRUBU:-rg-gozlemlenebilirlik}"

echo "Silinecek kaynaklar ($KAYNAK_GRUBU):"
az resource list -g "$KAYNAK_GRUBU" --query "[].{ad:name, tur:type}" -o table
read -r -p "Kaynak grubu ve içindeki HER ŞEY kalıcı olarak silinsin mi? (evet/hayir): " cevap
[ "$cevap" = "evet" ] || { echo "İptal edildi."; exit 0; }

# Log Analytics çalışma alanı normalde 14 gün "geçici silinmiş" kalır; --force ile hemen silinir
for ws in $(az monitor log-analytics workspace list -g "$KAYNAK_GRUBU" --query "[].name" -o tsv); do
  az monitor log-analytics workspace delete -g "$KAYNAK_GRUBU" -n "$ws" --force --yes
done

az group delete -n "$KAYNAK_GRUBU" --yes
echo "Kaynak grubu silindi."

read -r -p "Abonelik bütçesi (butce-gozlemlenebilirlik) da silinsin mi? (evet/hayir): " cevap
if [ "$cevap" = "evet" ]; then
  az consumption budget delete --budget-name butce-gozlemlenebilirlik || true
fi
echo "Kontrol: az group list -o table   (rg-gozlemlenebilirlik listede olmamalı)"
