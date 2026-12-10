#!/usr/bin/env python3
"""Trafik ve kasıtlı hata artışı üretici (yük + hata enjeksiyonu).

Senaryolar:
  normal : sadece normal trafik (anomali modelinin "normal"i öğrenmesi için)
  patlama: sadece hata patlaması
  demo   : normal (isinma) -> hata patlaması -> normale dönüş

Örnekler:
  python3 scripts/trafik_uretici.py --url https://app-siparis-xxx.azurewebsites.net --senaryo demo
  python3 scripts/trafik_uretici.py --url ... --senaryo normal --sure 3600 --hiz 1
  python3 scripts/trafik_uretici.py --url ... --senaryo patlama --hata-hedefi odeme --hata-orani 0.6 --sure 300

Sadece Python standart kütüphanesini kullanır (ek kurulum gerekmez).
"""

from __future__ import annotations

import argparse
import json
import random
import threading
import time
import urllib.error
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

URUNLER = ["kitap-001", "kalem-002", "defter-003", "canta-004"]
HEDEFLER = ["api", "stok", "odeme"]


def siparis_gonder(url: str, hata: str | None) -> tuple[int, float]:
    govde = json.dumps({"urun_id": random.choice(URUNLER), "adet": random.randint(1, 3)}).encode()
    basliklar = {"Content-Type": "application/json"}
    if hata:
        basliklar["X-Hata-Enjeksiyonu"] = hata
    istek = urllib.request.Request(f"{url}/api/siparis", data=govde, headers=basliklar, method="POST")
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(istek, timeout=30) as yanit:
            kod = yanit.status
    except urllib.error.HTTPError as exc:
        kod = exc.code
    except Exception:  # bağlantı hatası, zaman aşımı
        kod = 0
    return kod, (time.perf_counter() - t0) * 1000


def evre_calistir(ad: str, url: str, sure: int, hiz: float, hata_orani: float, hata_hedefi: str, esz: int) -> None:
    print(f"\n=== Evre: {ad} | süre={sure}s hız={hiz} istek/sn hata_orani={hata_orani:.0%} hedef={hata_hedefi} ===")
    sayac: Counter = Counter()
    gecikmeler: list[float] = []
    kilit = threading.Lock()

    def is_parcasi() -> None:
        hata = None
        if random.random() < hata_orani:
            hata = random.choice(HEDEFLER) if hata_hedefi == "karisik" else hata_hedefi
        kod, ms = siparis_gonder(url, hata)
        with kilit:
            sayac[kod] += 1
            gecikmeler.append(ms)

    bitis = time.time() + sure
    son_rapor = time.time()
    with ThreadPoolExecutor(max_workers=esz) as havuz:
        while time.time() < bitis:
            havuz.submit(is_parcasi)
            time.sleep(random.expovariate(hiz))  # Poisson geliş süreci
            if time.time() - son_rapor >= 15:
                son_rapor = time.time()
                with kilit:
                    toplam = sum(sayac.values())
                    hatali = sum(v for k, v in sayac.items() if k == 0 or k >= 500)
                    p95 = sorted(gecikmeler)[int(len(gecikmeler) * 0.95) - 1] if gecikmeler else 0
                print(f"  [{time.strftime('%H:%M:%S')}] toplam={toplam} hatalı={hatali} "
                      f"({(hatali / toplam if toplam else 0):.0%}) p95={p95:.0f}ms kodlar={dict(sayac)}")
    toplam = sum(sayac.values())
    print(f"  Evre bitti: {toplam} istek, kodlar={dict(sayac)}")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--url", required=True, help="siparis-api adresi (https://...)")
    p.add_argument("--senaryo", choices=["normal", "patlama", "demo"], default="demo")
    p.add_argument("--sure", type=int, default=600, help="normal/patlama senaryosunda süre (sn)")
    p.add_argument("--hiz", type=float, default=2.0, help="saniyedeki ortalama istek sayısı")
    p.add_argument("--hata-orani", type=float, default=0.5, help="patlama evresinde hatalı istek oranı")
    p.add_argument("--hata-hedefi", choices=HEDEFLER + ["karisik", "yavas", "cpu"], default="karisik")
    p.add_argument("--isinma", type=int, default=1800, help="demo: normal trafik süresi (sn)")
    p.add_argument("--patlama-suresi", type=int, default=600, help="demo: hata patlaması süresi (sn)")
    p.add_argument("--toparlanma", type=int, default=600, help="demo: patlama sonrası normal trafik (sn)")
    p.add_argument("--eszamanlilik", type=int, default=8)
    a = p.parse_args()
    url = a.url.rstrip("/")

    if a.senaryo == "normal":
        evre_calistir("normal", url, a.sure, a.hiz, 0.0, a.hata_hedefi, a.eszamanlilik)
    elif a.senaryo == "patlama":
        evre_calistir("hata-patlamasi", url, a.sure, a.hiz, a.hata_orani, a.hata_hedefi, a.eszamanlilik)
    else:
        evre_calistir("isinma (normal trafik)", url, a.isinma, a.hiz, 0.0, a.hata_hedefi, a.eszamanlilik)
        evre_calistir("HATA PATLAMASI", url, a.patlama_suresi, a.hiz, a.hata_orani, a.hata_hedefi, a.eszamanlilik)
        evre_calistir("toparlanma (normal trafik)", url, a.toparlanma, a.hiz, 0.0, a.hata_hedefi, a.eszamanlilik)
    print("\nBitti. 5-10 dk içinde Application Insights / Log Analytics'te ve e-postada sonuçları kontrol edin.")


if __name__ == "__main__":
    main()
