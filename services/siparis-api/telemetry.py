"""OpenTelemetry kurulumu (siparis-api ve odeme-servisi tarafından ortak kullanılır).

Buluta yüklendiğinde APPLICATIONINSIGHTS_CONNECTION_STRING ortam değişkeni
tanımlı olur; bu durumda Azure Monitor OpenTelemetry Distro kullanılır ve
izler (traces), metrikler ve loglar doğrudan Application Insights'a
(dolayısıyla Log Analytics çalışma alanına) gönderilir.

Yerel geliştirmede bağlantı dizesi yoksa:
  * OTEL_EXPORTER_OTLP_ENDPOINT tanımlıysa veriler OTLP ile (ör. Jaeger) gönderilir,
  * hiçbiri yoksa telemetri sadece W3C `traceparent` başlığını taşır (dışa aktarım yok).

Böylece kod hiçbir değişiklik yapmadan hem yerelde hem bulutta çalışır.
"""

from __future__ import annotations

import logging
import os

# Tüm servislerin logları bu ad alanının altında toplanır.
# Azure Monitor Distro sadece bu logger ağacındaki kayıtları gönderir,
# böylece kütüphanelerin gereksiz logları maliyet oluşturmaz.
LOGGER_AD_ALANI = "gozlem"


def telemetriyi_baslat(servis_adi: str) -> str:
    """Telemetriyi başlatır ve hangi modda çalışıldığını döndürür.

    Bu fonksiyon FastAPI uygulaması oluşturulmadan ÖNCE çağrılmalıdır;
    çünkü enstrümantasyon FastAPI ve requests kütüphanelerini yamalar.
    """
    # OTEL_SERVICE_NAME, Application Insights'ta "cloud_RoleName" olur
    # ve Uygulama Haritası'nda (Application Map) servis kutusunun adıdır.
    os.environ.setdefault("OTEL_SERVICE_NAME", servis_adi)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger(LOGGER_AD_ALANI).setLevel(logging.INFO)

    if os.getenv("APPLICATIONINSIGHTS_CONNECTION_STRING"):
        from azure.monitor.opentelemetry import configure_azure_monitor

        configure_azure_monitor(
            logger_name=LOGGER_AD_ALANI,
            enable_live_metrics=True,  # Portalda "Live Metrics" ekranı için
        )
        return "azure-monitor"

    # ---- Yerel mod: saf OpenTelemetry SDK ----
    from opentelemetry import trace
    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
    from opentelemetry.instrumentation.requests import RequestsInstrumentor
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider

    saglayici = TracerProvider(resource=Resource.create({"service.name": servis_adi}))
    mod = "yerel-propagasyon"
    if os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT"):
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.trace.export import BatchSpanProcessor

        saglayici.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
        mod = "yerel-otlp"
    trace.set_tracer_provider(saglayici)

    FastAPIInstrumentor().instrument()
    RequestsInstrumentor().instrument()
    return mod
