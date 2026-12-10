# Demo videosu senaryosu (8–10 dakika)

> Video **kendi sesinizle** anlatılmalı ve kodun en az bir kısmını sizin açıklamanız gerekiyor. Aşağıdaki metin bir taslaktır; kendi cümlelerinizle söyleyin.
> **Hazırlık (kayıttan 1 saat önce):** `python3 scripts/trafik_uretici.py --url <webAppUrl> --senaryo demo` başlatın. 30 dk normal trafik, ardından 10 dk hata patlaması olur. Kayda patlama başlamadan hemen önce başlayın veya patlama bittikten sonra sonuçları gösterin. E-postanın geldiğinden emin olun.

| Süre | Ekran | Anlatım |
|---|---|---|
| 0:00–0:45 | README başlığı | Kendinizi ve projeyi tanıtın: "Proje 18, bulut tabanlı merkezi log ve gözlemlenebilirlik. Amaç üç farklı bulut servisindeki bir uygulamanın log, metrik ve izlerini tek yerde toplamak, isteği uçtan uca izlemek ve hata artışını otomatik yakalamak." |
| 0:45–2:00 | `docs/mimari.svg` | Mimariyi anlatın: App Service'teki siparis-api, Functions'taki stok-fonksiyonu, Container Apps'teki odeme-servisi. OpenTelemetry → Application Insights → Log Analytics. Uyarı kuralları → Action Group → e-posta. |
| 2:00–3:30 | VS Code: `telemetry.py`, `app.py` | **Kodu kendiniz açıklayın:** `configure_azure_monitor` çağrısı neyi otomatik topluyor; `requests.get` çağrısına `traceparent` başlığının otomatik eklendiği; `X-Hata-Enjeksiyonu` başlığıyla kasıtlı hata üretimi; `siparis_sayaci` özel metriği. `host.json` içindeki `telemetryMode`. |
| 3:30–4:15 | Portal: kaynak grubu, `infra/main.bicep` | Tüm altyapının Bicep ile kod olarak kurulduğunu, F1/Flex/Container Apps ile ücretsiz katmanda kalındığını gösterin. |
| 4:15–5:00 | Web arayüzü | "Sipariş ver" ve ardından "Ödeme (Container) hatası" butonlarına basın. Yanıttaki `iz_kimligi` değerini kopyalayın. |
| 5:00–6:15 | Application Insights: Application map → Transaction search → End-to-end | Üç servisi ve aradaki çağrıları gösterin. Hatalı işlemde hatanın odeme-servisinde başlayıp API'ye nasıl yansıdığını zaman çizelgesinde gösterin. `03_uctan_uca_iz.kql` ile aynı izi KQL'de gösterin. |
| 6:15–7:15 | Workbook panosu | Hata oranı, gecikme P95, CPU/bellek grafikleri. Patlama döneminde hata oranının sıçradığını ve anomali grafiğindeki işaretli noktayı gösterin. |
| 7:15–8:15 | Monitor → Alerts + e-posta | Tetiklenen "Hata Artışı Anomalisi (KQL)" uyarısı ve gelen e-posta. `series_decompose_anomalies` mantığını bir cümleyle anlatın. Tespit süresini söyleyin. |
| 8:15–9:15 | README §9, Cost Management | Log saklama analizi: alım ve saklama farkı, 30 → 365 gün etkisi. Bütçe uyarısı ve gerçek harcama. |
| 9:15–10:00 | Terminal: `temizlik.sh` (çalıştırmadan) | Kaynakların nasıl silineceğini anlatın. Kısa özet ve kapanış. |

## Olası görüşme soruları (5 dk Zoom) ve kısa cevaplar

- **Neden OpenTelemetry?** Satıcıdan bağımsız açık standart. Aynı kod yerelde Jaeger'a, bulutta Application Insights'a veri gönderiyor; sadece ortam değişkeni değişiyor.
- **Dağıtık iz nasıl çalışıyor?** İlk servis trace-id üretir. Her HTTP çağrısında W3C `traceparent` başlığı ile taşınır. Diğer servisler aynı trace-id ile span açar, Application Insights bunları Operation ID ile birleştirir.
- **Stok fonksiyonu çökerse ne olur?** API 502 döner, siparis-api ve stok-fonksiyonu kırmızıya döner. Application Map'te bağımlılık okunda hata oranı görünür, istisna AppExceptions'a düşer, hata oranı artarsa anomali uyarısı tetiklenir. Ödeme çağrılmaz, yani para çekilmez.
- **Log Analytics çökerse/kota dolarsa ne olur?** Uygulama çalışmaya devam eder (telemetri asenkron gönderilir), ama o süre boyunca gözlemlenebilirlik kaybolur. Günlük kota dolarsa yeni loglar ertesi güne kadar alınmaz.
- **Anomali tespiti eşikten neden daha iyi?** Sabit eşik trafiğe göre ayarlanamaz: gece az trafikte %20 çok, yoğun saatte az olabilir. Anomali modeli serinin normal davranışını (trend/mevsimsellik) öğrenip ondan sapmayı yakalar.
- **Maliyeti ne belirliyor?** Asıl kalem log alım hacmi (GB). Saklama süresi uzadıkça doğrusal artar. Arşiv katmanı ve örnekleme ile azaltılabilir.
- **Neden ACR yerine GHCR?** ACR Basic günlük ücretli. GHCR ücretsiz ve GitHub Actions ile entegre.
