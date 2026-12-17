#!/usr/bin/env python3
"""Log saklama süresinin maliyete etkisi - kısa analiz.

Varsayılan fiyatlar Azure Retail Prices API'den alınmıştır
(Austria East, USD, Aralık 2026; arşiv ve Basic Logs fiyatı Sweden Central'dan; güncel fiyat için Azure fiyat hesaplayıcısına bakın):
  * Analytics Logs alım       : 2.99 $/GB (ayda ilk 5 GB ücretsiz)
  * Etkileşimli saklama        : 0.13 $/GB/ay (ilk 31 gün ücretsiz;
                                 Application Insights verisi için 90 gün ücretsiz)
  * Uzun süreli (arşiv) saklama: 0.0258 $/GB/ay

Model: Kararlı durumda (sabit günlük hacim) depolanan veri miktarı
  ücretli_gb = günlük_gb * max(0, saklama_gün - ücretsiz_gün)
aylık saklama maliyeti = ücretli_gb * birim_fiyat.

Kullanım:
  python3 scripts/log_saklama_maliyeti.py --gunluk-gb 0.05
  python3 scripts/log_saklama_maliyeti.py --gunluk-gb 2 --arsiv
Gerçek günlük hacmi bulmak için queries/07_log_hacmi_maliyet.kql sorgusunu çalıştırın.
"""
import argparse

ALIM = 2.99
UCRETSIZ_GB_AY = 5.0
ETKILESIMLI = 0.13
ARSIV = 0.0258
GUN_AY = 30.4


def hesapla(gunluk_gb: float, saklama_gun: int, ucretsiz_gun: int, arsiv: bool):
    aylik_gb = gunluk_gb * GUN_AY
    alim = max(0.0, aylik_gb - UCRETSIZ_GB_AY) * ALIM
    if arsiv:
        # Etkileşimli kısmı ücretsiz süreyle sınırla, kalanını arşivde tut
        saklama = gunluk_gb * max(0, saklama_gun - ucretsiz_gun) * ARSIV
    else:
        saklama = gunluk_gb * max(0, saklama_gun - ucretsiz_gun) * ETKILESIMLI
    return aylik_gb, alim, saklama


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--gunluk-gb", type=float, default=0.05, help="günlük log hacmi (GB)")
    p.add_argument("--ucretsiz-gun", type=int, default=31, help="ücretsiz saklama günü (App Insights için 90)")
    p.add_argument("--arsiv", action="store_true", help="ücretsiz süreden sonrası uzun süreli (arşiv) katmanda")
    a = p.parse_args()

    print(f"Günlük hacim: {a.gunluk_gb} GB  | ücretsiz saklama: {a.ucretsiz_gun} gün | "
          f"katman: {'arşiv' if a.arsiv else 'etkileşimli'}\n")
    print(f"{'Saklama (gün)':>14} {'Aylık alım GB':>14} {'Alım $/ay':>10} {'Saklama $/ay':>13} {'Toplam $/ay':>12}")
    for gun in (30, 90, 180, 365, 730):
        aylik_gb, alim, saklama = hesapla(a.gunluk_gb, gun, a.ucretsiz_gun, a.arsiv)
        print(f"{gun:>14} {aylik_gb:>14.2f} {alim:>10.2f} {saklama:>13.2f} {alim + saklama:>12.2f}")
    print("\nYorum: Alım maliyeti saklama süresinden bağımsızdır; saklama maliyeti süreyle doğrusal artar.")


if __name__ == "__main__":
    main()
