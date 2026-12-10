"""odeme-servisi: Azure Container Apps üzerinde çalışan konteyner servisi.

siparis-api'den gelen ödeme isteklerini işler. Gelen istekteki W3C
`traceparent` başlığı FastAPI enstrümantasyonu tarafından okunur; böylece bu
servisteki işlem, siparişi başlatan isteğin "çocuğu" olarak aynı ize bağlanır.

Hata enjeksiyonu (`X-Hata-Enjeksiyonu` başlığı):
  odeme -> HTTP 500 + exception
  yavas -> 2-4 sn gecikme (gecikme anomalisi gösterimi)
  cpu   -> ~300 ms CPU yükü (kaynak kullanımı gösterimi)
"""

from __future__ import annotations

import logging
import os
import random
import time
import uuid

from telemetry import LOGGER_AD_ALANI, telemetriyi_baslat

TELEMETRI_MODU = telemetriyi_baslat("odeme-servisi")

from fastapi import FastAPI, Header  # noqa: E402
from opentelemetry import metrics, trace  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402

log = logging.getLogger(f"{LOGGER_AD_ALANI}.odeme_servisi")
tracer = trace.get_tracer("odeme-servisi")
meter = metrics.get_meter("odeme-servisi")
odeme_tutari = meter.create_histogram("odeme_tutari_tl", unit="TL", description="Alınan ödeme tutarları")

TEMEL_HATA_ORANI = float(os.getenv("TEMEL_HATA_ORANI", "0"))

app = FastAPI(title="Ödeme Servisi", version="1.0.0")


class OdemeHatasi(RuntimeError):
    """Kasıtlı üretilen ödeme hatası."""


class OdemeIstegi(BaseModel):
    siparis_id: str
    tutar: float = Field(gt=0)


@app.get("/saglik")
def saglik() -> dict:
    return {"durum": "ok", "servis": "odeme-servisi", "telemetri": TELEMETRI_MODU}


def _cpu_yaki(sure_ms: int) -> None:
    """Kaynak kullanımı grafiğinde görülsün diye kısa süreli CPU yükü üretir."""
    bitis = time.perf_counter() + sure_ms / 1000
    x = 0
    while time.perf_counter() < bitis:
        x += 1


@app.post("/odeme")
def odeme_al(istek: OdemeIstegi, x_hata_enjeksiyonu: str | None = Header(default=None)) -> dict:
    hata = (x_hata_enjeksiyonu or "").strip().lower()
    ek = {"siparis_id": istek.siparis_id, "tutar": istek.tutar, "hata_enjeksiyonu": hata or "yok"}
    span = trace.get_current_span()
    span.set_attribute("siparis.id", istek.siparis_id)
    span.set_attribute("odeme.tutar", istek.tutar)

    # Banka/ödeme sağlayıcısı çağrısını simüle eden alt span
    with tracer.start_as_current_span("banka-provizyon") as banka_span:
        gecikme = random.uniform(0.03, 0.12)
        if hata == "yavas":
            gecikme = random.uniform(2.0, 4.0)
            log.warning("Banka yanıtı gecikiyor", extra=ek)
        time.sleep(gecikme)
        if hata == "cpu":
            _cpu_yaki(300)
        banka_span.set_attribute("banka.gecikme_ms", round(gecikme * 1000))

        if hata == "odeme" or random.random() < TEMEL_HATA_ORANI:
            log.error("Ödeme reddedildi (simülasyon)", extra=ek)
            # Yakalanmayan istisna -> HTTP 500, App Insights'ta exception kaydı
            raise OdemeHatasi(f"Banka provizyonu başarısız (siparis {istek.siparis_id})")

    odeme_tutari.record(istek.tutar)
    odeme_no = "ODM-" + uuid.uuid4().hex[:10].upper()
    log.info("Ödeme alındı", extra={**ek, "odeme_no": odeme_no})
    return {"odeme_no": odeme_no, "durum": "onaylandi", "tutar": istek.tutar}
