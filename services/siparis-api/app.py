"""siparis-api: Azure App Service üzerinde çalışan web servisi (giriş noktası).

İstek yolculuğu (dağıtık iz):
    Kullanıcı ──► siparis-api (App Service)
                     ├──► stok-fonksiyonu (Azure Functions)   GET  /api/stok
                     └──► odeme-servisi  (Container Apps)    POST /odeme

`requests` kütüphanesi OpenTelemetry ile enstrümante edildiği için her giden
çağrıya otomatik olarak W3C `traceparent` başlığı eklenir. Böylece üç farklı
bulut servisindeki işlemler Application Insights'ta aynı "Operation ID"
altında tek bir uçtan uca iz olarak görünür.

Hata enjeksiyonu: `X-Hata-Enjeksiyonu` başlığı ile kasıtlı hata üretilir.
Değerler: api | stok | odeme | yavas | cpu  (alt servislere aynen iletilir)
"""

from __future__ import annotations

import logging
import os
import random
import time
import uuid

from telemetry import LOGGER_AD_ALANI, telemetriyi_baslat

TELEMETRI_MODU = telemetriyi_baslat("siparis-api")

import requests  # noqa: E402  (enstrümantasyondan sonra içe aktarılmalı)
from fastapi import FastAPI, Header, HTTPException  # noqa: E402
from fastapi.responses import HTMLResponse  # noqa: E402
from opentelemetry import metrics, trace  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402

log = logging.getLogger(f"{LOGGER_AD_ALANI}.siparis_api")
tracer = trace.get_tracer("siparis-api")
meter = metrics.get_meter("siparis-api")

# Özel (iş) metrikleri -> Application Insights "customMetrics" / AppMetrics tablosu
siparis_sayaci = meter.create_counter(
    "siparis_sayisi", unit="1", description="Sonucuna göre oluşturulan sipariş sayısı"
)
siparis_suresi = meter.create_histogram(
    "siparis_islem_suresi_ms", unit="ms", description="Siparişin uçtan uca işlenme süresi"
)

STOK_URL = os.getenv("STOK_FONKSIYON_URL", "http://localhost:7071/api/stok")
STOK_ANAHTARI = os.getenv("STOK_FONKSIYON_ANAHTARI", "")
ODEME_URL = os.getenv("ODEME_SERVIS_URL", "http://localhost:8081/odeme")
# Gerçekçi bir taban çizgisi için düşük oranlı rastgele hata (ör. 0.01 = %1)
TEMEL_HATA_ORANI = float(os.getenv("TEMEL_HATA_ORANI", "0"))
ZAMAN_ASIMI_SN = float(os.getenv("ALT_SERVIS_ZAMAN_ASIMI_SN", "10"))
GECERLI_HATALAR = {"api", "stok", "odeme", "yavas", "cpu"}

URUN_FIYATLARI = {"kitap-001": 120.0, "kalem-002": 15.5, "defter-003": 42.0, "canta-004": 650.0}

app = FastAPI(title="Sipariş API", version="1.0.0")


class SimuleEdilmisHata(RuntimeError):
    """Kasıtlı üretilen hata; Application Insights'ta 'exceptions' olarak görünür."""


class SiparisIstegi(BaseModel):
    urun_id: str = Field("kitap-001", description="Ürün kimliği")
    adet: int = Field(1, ge=1, le=100)


@app.get("/saglik")
def saglik() -> dict:
    """Sağlık kontrolü (App Service health check için)."""
    return {"durum": "ok", "servis": "siparis-api", "telemetri": TELEMETRI_MODU}


@app.get("/api/urunler")
def urunler() -> dict:
    return {"urunler": [{"urun_id": k, "fiyat": v} for k, v in URUN_FIYATLARI.items()]}


@app.post("/api/siparis")
def siparis_olustur(
    istek: SiparisIstegi,
    x_hata_enjeksiyonu: str | None = Header(default=None),
) -> dict:
    baslangic = time.perf_counter()
    siparis_id = str(uuid.uuid4())
    hata = (x_hata_enjeksiyonu or "").strip().lower()
    if hata not in GECERLI_HATALAR:
        hata = ""

    # Geçerli span'e iş bilgisi ekle: KQL ile siparis.id üzerinden arama yapılabilir
    span = trace.get_current_span()
    span.set_attribute("siparis.id", siparis_id)
    span.set_attribute("siparis.urun_id", istek.urun_id)
    span.set_attribute("siparis.adet", istek.adet)
    if hata:
        span.set_attribute("hata.enjeksiyonu", hata)

    ek = {"siparis_id": siparis_id, "urun_id": istek.urun_id, "hata_enjeksiyonu": hata or "yok"}
    log.info("Sipariş alındı", extra=ek)

    try:
        if hata == "api" or random.random() < TEMEL_HATA_ORANI:
            raise SimuleEdilmisHata(f"siparis-api içinde simüle edilmiş hata (siparis {siparis_id})")

        alt_basliklar = {"X-Hata-Enjeksiyonu": hata} if hata else {}

        # 1) Stok kontrolü -> Azure Function
        with tracer.start_as_current_span("stok-kontrolu"):
            stok_basliklari = dict(alt_basliklar)
            if STOK_ANAHTARI:
                stok_basliklari["x-functions-key"] = STOK_ANAHTARI
            try:
                stok_yaniti = requests.get(
                    STOK_URL,
                    params={"urun_id": istek.urun_id, "adet": istek.adet},
                    headers=stok_basliklari,
                    timeout=ZAMAN_ASIMI_SN,
                )
            except requests.RequestException as exc:
                log.error("Stok servisine ulaşılamadı: %s", exc, extra=ek)
                raise HTTPException(status_code=503, detail="Stok servisine ulaşılamadı") from exc
            if stok_yaniti.status_code != 200:
                log.error("Stok servisi hata döndü: HTTP %s", stok_yaniti.status_code, extra=ek)
                raise HTTPException(status_code=502, detail="Stok servisi hata döndü")
            stok = stok_yaniti.json()
            if not stok.get("stokta_var"):
                siparis_sayaci.add(1, {"sonuc": "stok_yok"})
                log.warning("Stok yetersiz", extra=ek)
                raise HTTPException(status_code=409, detail="Stok yetersiz")

        # 2) Ödeme -> Container Apps
        tutar = round(URUN_FIYATLARI.get(istek.urun_id, 100.0) * istek.adet, 2)
        with tracer.start_as_current_span("odeme-al"):
            try:
                odeme_yaniti = requests.post(
                    ODEME_URL,
                    json={"siparis_id": siparis_id, "tutar": tutar},
                    headers=alt_basliklar,
                    timeout=ZAMAN_ASIMI_SN,
                )
            except requests.RequestException as exc:
                log.error("Ödeme servisine ulaşılamadı: %s", exc, extra=ek)
                raise HTTPException(status_code=503, detail="Ödeme servisine ulaşılamadı") from exc
            if odeme_yaniti.status_code != 200:
                log.error("Ödeme servisi hata döndü: HTTP %s", odeme_yaniti.status_code, extra=ek)
                raise HTTPException(status_code=502, detail="Ödeme servisi hata döndü")
            odeme = odeme_yaniti.json()

    except HTTPException as exc:
        if exc.status_code >= 500:
            siparis_sayaci.add(1, {"sonuc": "hata"})
        raise
    except SimuleEdilmisHata:
        siparis_sayaci.add(1, {"sonuc": "hata"})
        log.exception("Sipariş işlenirken hata oluştu", extra=ek)
        raise
    finally:
        siparis_suresi.record((time.perf_counter() - baslangic) * 1000, {"urun_id": istek.urun_id})

    siparis_sayaci.add(1, {"sonuc": "basarili"})
    log.info("Sipariş tamamlandı", extra={**ek, "tutar": tutar})
    return {
        "siparis_id": siparis_id,
        "durum": "onaylandi",
        "tutar": tutar,
        "odeme_no": odeme.get("odeme_no"),
        "iz_kimligi": format(span.get_span_context().trace_id, "032x"),
    }


@app.get("/", response_class=HTMLResponse)
def ana_sayfa() -> str:
    return ANA_SAYFA_HTML


ANA_SAYFA_HTML = """<!doctype html>
<html lang="tr"><head><meta charset="utf-8"><title>Gözlemlenebilirlik Demo - Sipariş</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
 body{font-family:system-ui,Segoe UI,sans-serif;max-width:760px;margin:40px auto;padding:0 16px;color:#1f2937}
 h1{font-size:1.5rem} .kart{border:1px solid #e5e7eb;border-radius:10px;padding:16px;margin:12px 0}
 button{padding:8px 14px;margin:4px;border-radius:8px;border:1px solid #d1d5db;background:#f9fafb;cursor:pointer}
 button.ana{background:#2563eb;color:#fff;border-color:#2563eb} pre{background:#f3f4f6;padding:12px;border-radius:8px;white-space:pre-wrap}
</style></head><body>
<h1>Bulut Tabanlı Merkezi Log ve Gözlemlenebilirlik – Demo</h1>
<p>Her sipariş üç bulut servisinden geçer: <b>App Service</b> (bu sayfa) → <b>Azure Functions</b> (stok) → <b>Container Apps</b> (ödeme).
Tüm loglar, metrikler ve izler Application Insights / Log Analytics'te toplanır.</p>
<div class="kart">
 <label>Ürün: <select id="urun"><option>kitap-001</option><option>kalem-002</option><option>defter-003</option><option>canta-004</option></select></label>
 <label>Adet: <input id="adet" type="number" value="1" min="1" max="100" style="width:60px"></label><br>
 <button class="ana" onclick="gonder('')">Sipariş ver</button>
 <span>Kasıtlı hata:</span>
 <button onclick="gonder('api')">API hatası</button>
 <button onclick="gonder('stok')">Stok (Function) hatası</button>
 <button onclick="gonder('odeme')">Ödeme (Container) hatası</button>
 <button onclick="gonder('yavas')">Yavaş ödeme</button>
</div>
<pre id="sonuc">Sonuç burada görünecek.</pre>
<script>
async function gonder(hata){
  const h={'Content-Type':'application/json'}; if(hata) h['X-Hata-Enjeksiyonu']=hata;
  const t0=performance.now();
  const r=await fetch('/api/siparis',{method:'POST',headers:h,body:JSON.stringify({urun_id:document.getElementById('urun').value,adet:+document.getElementById('adet').value})});
  const metin=await r.text();
  document.getElementById('sonuc').textContent='HTTP '+r.status+' ('+Math.round(performance.now()-t0)+' ms)\\n'+metin;
}
</script></body></html>"""
