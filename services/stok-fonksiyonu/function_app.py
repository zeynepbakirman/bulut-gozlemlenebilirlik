"""stok-fonksiyonu: Azure Functions (Flex Consumption, Python) üzerinde çalışan bulut fonksiyonu.

siparis-api tarafından çağrılır ve ürünün stokta olup olmadığını döndürür.

Gözlemlenebilirlik:
  * host.json içindeki "telemetryMode": "OpenTelemetry" ve
    PYTHON_APPLICATIONINSIGHTS_ENABLE_TELEMETRY=true uygulama ayarı ile
    Functions çalışma zamanı OpenTelemetry kullanır.
  * Gelen istekteki `traceparent` başlığı Functions host'u tarafından okunur;
    bu fonksiyonun çalışması siparis-api'nin başlattığı izin bir parçası olur.
  * `logging` ile yazılan loglar Application Insights "traces" (AppTraces)
    tablosuna, istisnalar "exceptions" (AppExceptions) tablosuna düşer.
"""

import json
import logging
import random
import time

import azure.functions as func

# Güvenlik: FUNCTION seviyesi -> çağıran taraf "x-functions-key" başlığı göndermeli.
app = func.FunctionApp(http_auth_level=func.AuthLevel.FUNCTION)

log = logging.getLogger("gozlem.stok_fonksiyonu")

# Demo amaçlı sabit stok tablosu (gerçek sistemde veritabanı olurdu)
STOK = {"kitap-001": 250, "kalem-002": 1000, "defter-003": 400, "canta-004": 3}


class StokServisiHatasi(RuntimeError):
    """Kasıtlı üretilen stok hatası."""


@app.route(route="stok", methods=["GET"])
def stok_kontrol(req: func.HttpRequest) -> func.HttpResponse:
    urun_id = req.params.get("urun_id", "")
    try:
        adet = int(req.params.get("adet", "1"))
    except ValueError:
        return func.HttpResponse(
            json.dumps({"hata": "adet tamsayı olmalı"}), status_code=400, mimetype="application/json"
        )
    hata = (req.headers.get("x-hata-enjeksiyonu") or "").strip().lower()

    # Veritabanı sorgusunu simüle eden gecikme
    time.sleep(random.uniform(0.02, 0.10))

    if hata == "stok":
        log.error("Stok veritabanına bağlanılamadı (simülasyon) urun_id=%s", urun_id)
        # Yakalanmayan istisna -> Functions HTTP 500 döner ve exception olarak kaydedilir
        raise StokServisiHatasi(f"Stok veritabanı zaman aşımı (urun_id={urun_id})")

    mevcut = STOK.get(urun_id, 0)
    stokta_var = mevcut >= adet
    log.info("Stok kontrol edildi urun_id=%s adet=%s mevcut=%s stokta_var=%s", urun_id, adet, mevcut, stokta_var)

    govde = {"urun_id": urun_id, "istenen": adet, "mevcut": mevcut, "stokta_var": stokta_var}
    return func.HttpResponse(json.dumps(govde), status_code=200, mimetype="application/json")
