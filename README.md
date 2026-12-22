# Bulut Tabanlı Merkezi Log ve Gözlemlenebilirlik Sistemi

**Ders:** Bulut Bilişim · **Proje no:** 18 · **Kategori:** DevOps · **Bulut:** Microsoft Azure (Azure for Students)

> Üç farklı Azure servisinde (App Service, Azure Functions, Container Apps) çalışan bir sipariş uygulamasının **logları, metrikleri ve istek izleri** OpenTelemetry ile Azure Monitor'de (Application Insights + Log Analytics) toplanır. Bir isteğin servisler arasındaki yolculuğu uçtan uca izlenir. Anormal hata artışları anomali tespiti ile yakalanır ve e-posta uyarısına dönüşür.

| Teslim | Konum |
|---|---|
| Kaynak kod | [`services/`](services/) |
| Altyapı kodu (IaC, Bicep) | [`infra/`](infra/) |
| Mimari diyagram | [`docs/mimari.svg`](docs/mimari.svg) |
| KQL sorguları | [`queries/`](queries/) |
| Kurulum / temizlik betikleri | [`scripts/`](scripts/) |
| Demo video senaryosu | [`docs/demo-video-senaryosu.md`](docs/demo-video-senaryosu.md) |
| Ekran görüntüleri | [`docs/ekran-goruntuleri/`](docs/ekran-goruntuleri/) |
| Demo videosu | [YouTube (liste dışı)](https://youtu.be/62R1kRcexmQ) |

---

## İçindekiler

1. [Amaç](#1-amaç)
2. [Mimari](#2-mimari)
3. [Kullanılan bulut servisleri](#3-kullanılan-bulut-servisleri)
4. [Uygulama ve enstrümantasyon](#4-uygulama-ve-enstrümantasyon)
5. [Dağıtık iz (distributed tracing)](#5-dağıtık-iz-distributed-tracing)
6. [Pano, KQL sorguları ve anomali tespiti](#6-pano-kql-sorguları-ve-anomali-tespiti)
7. [Kurulum](#7-kurulum)
8. [Sonuçlar](#8-sonuçlar)
9. [Maliyet ve log saklama analizi](#9-maliyet-ve-log-saklama-analizi)
10. [Güvenlik](#10-güvenlik)
11. [Kaynakların temizlenmesi](#11-kaynakların-temizlenmesi)
12. [Sınırlamalar ve geliştirme fikirleri](#12-sınırlamalar-ve-geliştirme-fikirleri)
13. [Ekler: konsol ekran görüntüleri ve harcama özeti](#13-ekler-konsol-ekran-görüntüleri-ve-harcama-özeti)
14. [Yapay zekâ kullanım beyanı](#14-yapay-zekâ-kullanım-beyanı)

---

## 1. Amaç

Modern uygulamalar tek bir sunucuda değil, farklı türdeki bulut servislerine dağılmış şekilde çalışır. Bir kullanıcı isteği bir web servisinden girip bir sunucusuz fonksiyona ve bir konteynere uğrayabilir. Bir sorun olduğunda her servisin logunu ayrı ayrı açmak hem yavaştır hem de sorunun **hangi serviste** başladığını göstermez.

Bu projenin amaçları:

- Farklı bulut servislerinde çalışan bileşenlerin **log, metrik ve izlerini tek bir merkezde** toplamak (merkezi log),
- Bir isteğin servisler arasındaki yolculuğunu **uçtan uca izlemek** (distributed tracing),
- Hata oranı, gecikme ve kaynak kullanımını **tek bir panoda** göstermek,
- Kasıtlı oluşturulan bir **hata artışını anomali tespiti ile otomatik yakalayıp e-posta ile uyarmak**,
- **Log saklama süresinin maliyete etkisini** analiz etmek.

Gözlemlenebilirliğin üç temel sinyali bu projede şöyle karşılanır:

| Sinyal | Ne sorusuna cevap verir? | Projede nerede? |
|---|---|---|
| **Log** | Ne oldu? | `logging` → AppTraces / AppExceptions, konteyner ve App Service platform logları |
| **Metrik** | Ne kadar / ne sıklıkla? | İstek sayısı, hata oranı, gecikme, CPU/bellek, özel `siparis_sayisi` metriği |
| **İz (trace)** | Nerede ve hangi sırayla? | W3C `traceparent` ile 3 servis arasında tek trace-id, Application Map |

## 2. Mimari

![Mimari diyagram](docs/mimari.svg)

```mermaid
flowchart LR
    K[Kullanıcı / trafik_uretici.py] -->|POST /api/siparis| A[siparis-api<br/>App Service]
    A -->|GET /api/stok<br/>traceparent| F[stok-fonksiyonu<br/>Azure Functions]
    A -->|POST /odeme<br/>traceparent| C[odeme-servisi<br/>Container Apps]
    A -.OpenTelemetry.-> AI[(Application Insights)]
    F -.OpenTelemetry.-> AI
    C -.OpenTelemetry.-> AI
    AI --> LA[(Log Analytics<br/>KQL)]
    A -.Diagnostic Settings.-> LA
    F -.Diagnostic Settings.-> LA
    C -.Konsol logları.-> LA
    LA --> W[Workbook panosu]
    LA --> U{Uyarı kuralları<br/>anomali tespiti}
    AI --> U
    U --> AG[Action Group] --> E[E-posta]
```

**İstek akışı:** Kullanıcı `siparis-api`'ye sipariş gönderir → API önce **stok fonksiyonunu** çağırır → stok varsa **ödeme konteynerini** çağırır → sonucu döndürür.

**Telemetri akışı:** Üç servis de OpenTelemetry ile enstrümante edilmiştir. İzler, metrikler ve loglar Azure Monitor OpenTelemetry Distro ile **aynı Application Insights** kaynağına gönderilir. Application Insights *workspace tabanlı* olduğu için tüm veriler **tek bir Log Analytics çalışma alanında** (merkezi log deposu) saklanır. Ayrıca App Service HTTP logları, Functions host logları ve konteyner stdout logları da *Diagnostic Settings* / Container Apps log entegrasyonu ile aynı çalışma alanına gider.

**Uyarı akışı:** Uyarı kuralları Log Analytics sorgularını ve Application Insights metriklerini değerlendirir. Kural tetiklenince **Action Group** e-posta gönderir.

## 3. Kullanılan bulut servisleri

| Servis | Rolü | Neden seçildi? | Plan / maliyet |
|---|---|---|---|
| **Azure App Service** (Linux) | `siparis-api` web servisi | Klasik PaaS web servisi örneği; kod yükle-çalıştır | F1 (ücretsiz) |
| **Azure Functions** (Flex Consumption) | `stok-fonksiyonu` bulut fonksiyonu | Sunucusuz (serverless), istek yokken ücret yok | Aylık ücretsiz kota içinde |
| **Azure Container Apps** | `odeme-servisi` konteyneri | Yönetilen konteyner, 0 replikaya ölçeklenir | Aylık ücretsiz kota içinde |
| **Application Insights** | APM: izler, Application Map, Live Metrics, Akıllı Algılama | Dağıtık iz görselleştirme ve ML tabanlı hata anomalisi | Veri Log Analytics'ten ücretlenir |
| **Log Analytics** | Merkezi log deposu, KQL sorguları | Tüm sinyaller tek yerde, güçlü sorgu dili | İlk 5 GB/ay ücretsiz |
| **Azure Monitor Alerts** | Anomali ve eşik uyarıları | Akıllı algılama, dinamik eşik, KQL anomali fonksiyonları | Log uyarısı ~1,5 $/ay |
| **Action Groups** | E-posta bildirimi | Uyarıları kişilere yönlendirme | 1.000 e-posta/ay ücretsiz |
| **Azure Workbooks** | Pano | KQL tabanlı, kodla (IaC) oluşturulabilen pano | Ücretsiz |
| **Cost Management** | Bütçe uyarısı | Maliyet sürprizlerine karşı | Ücretsiz |
| **Azure Storage** | Function App kod paketi ve durum | Flex Consumption gereksinimi | Kuruşlar |
| GitHub Actions + **GHCR** | CI: test + konteyner imajı | Ücretsiz konteyner kayıt deposu (ACR ücretini önler) | Ücretsiz |

**Neden Azure?** Azure for Students hesabı kredi kartı gerektirmeden kredi sağlar; Application Insights'ın *Application Map* ve *uçtan uca işlem* ekranları dağıtık izi en kolay gösteren araçlardandır. AWS karşılıkları: App Service ↔ Elastic Beanstalk, Functions ↔ Lambda, Container Apps ↔ ECS Fargate, Application Insights ↔ X-Ray, Log Analytics ↔ CloudWatch Logs, Action Group ↔ SNS.

## 4. Uygulama ve enstrümantasyon

Senaryo basit bir e-ticaret siparişidir. Her servis Python ile yazılmıştır:

| Servis | Dosya | Uç noktalar |
|---|---|---|
| siparis-api | [`services/siparis-api/app.py`](services/siparis-api/app.py) | `GET /` (demo arayüzü), `POST /api/siparis`, `GET /api/urunler`, `GET /saglik` |
| stok-fonksiyonu | [`services/stok-fonksiyonu/function_app.py`](services/stok-fonksiyonu/function_app.py) | `GET /api/stok?urun_id=&adet=` |
| odeme-servisi | [`services/odeme-servisi/main.py`](services/odeme-servisi/main.py) | `POST /odeme`, `GET /saglik` |

**OpenTelemetry kurulumu** ([`telemetry.py`](services/siparis-api/telemetry.py)):

```python
if os.getenv("APPLICATIONINSIGHTS_CONNECTION_STRING"):
    from azure.monitor.opentelemetry import configure_azure_monitor
    configure_azure_monitor(logger_name="gozlem", enable_live_metrics=True)
```

Bu tek çağrı FastAPI'ye gelen istekleri (*request*), `requests` ile yapılan giden çağrıları (*dependency*), Python `logging` kayıtlarını (*trace/log*) ve performans sayaçlarını otomatik toplar. `OTEL_SERVICE_NAME` ortam değişkeni Application Insights'ta `cloud_RoleName` / `AppRoleName` olur. Uygulama Haritası'ndaki kutu adları buradan gelir.

Azure Functions tarafında kod değişikliği gerekmez. [`host.json`](services/stok-fonksiyonu/host.json) içindeki `"telemetryMode": "OpenTelemetry"` ve `PYTHON_APPLICATIONINSIGHTS_ENABLE_TELEMETRY=true` uygulama ayarı yeterlidir.

**Özel telemetri:**
- Span öznitelikleri: `siparis.id`, `siparis.urun_id`, `odeme.tutar`, `hata.enjeksiyonu`
- Özel spanlar: `stok-kontrolu`, `odeme-al`, `banka-provizyon`
- Özel metrikler: `siparis_sayisi` (sonuca göre), `siparis_islem_suresi_ms`, `odeme_tutari_tl`
- Yapılandırılmış loglar: `extra={"siparis_id": ...}` → AppTraces `Properties.siparis_id`

**Hata enjeksiyonu:** `X-Hata-Enjeksiyonu` HTTP başlığı alt servislere aynen iletilir:

| Değer | Etki |
|---|---|
| `api` | siparis-api istisna fırlatır (HTTP 500) |
| `stok` | stok-fonksiyonu istisna fırlatır → API 502 döner |
| `odeme` | odeme-servisi istisna fırlatır → API 502 döner |
| `yavas` | ödeme 2–4 sn gecikir (gecikme anomalisi) |
| `cpu` | ödeme servisinde ~300 ms CPU yükü |

Ayrıca `TEMEL_HATA_ORANI=0.01` ile gerçekçi bir **%1 taban hata oranı** vardır. Anomali modeli "normal"i bu taban üzerinden öğrenir.

## 5. Dağıtık iz (distributed tracing)

1. Kullanıcının isteği `siparis-api`'ye gelir. OpenTelemetry yeni bir **trace-id** üretir.
2. API `requests.get(...)` ile stok fonksiyonunu çağırdığında enstrümantasyon isteğe otomatik olarak W3C başlığını ekler:
   `traceparent: 00-<trace-id>-<parent-span-id>-01`
3. Functions host'u ve odeme-servisindeki FastAPI bu başlığı okur ve kendi spanlarını **aynı trace-id** altında oluşturur.
4. Application Insights'ta trace-id = **Operation ID** olur. *Transaction search → End-to-end transaction details* ekranı üç servisi tek bir zaman çizelgesinde gösterir. Application Map servisleri ve aralarındaki çağrıları (hata oranı ve gecikmeyle) çizer.

API yanıtındaki `iz_kimligi` alanı bu trace-id'dir. [`queries/03_uctan_uca_iz.kql`](queries/03_uctan_uca_iz.kql) sorgusuna yapıştırılarak isteğin üç servisteki tüm kayıtları (istek, bağımlılık, log, istisna) sırasıyla listelenir.

> Yerel doğrulama: Üç servis yerelde çalıştırılıp OTLP ile toplandığında bir siparişin `siparis-api`, `stok-fonksiyonu` ve `odeme-servisi` spanlarının **aynı trace-id**'yi taşıdığı, hata enjeksiyonunda ise hatanın `banka-provizyon` → `POST /odeme` → `odeme-al` → `POST /api/siparis` zinciri boyunca yukarı taşındığı görülmüştür.

## 6. Pano, KQL sorguları ve anomali tespiti

### 6.1 Pano (Azure Workbook)

[`infra/modules/pano.json`](infra/modules/pano.json) Bicep ile otomatik oluşturulur (*Portal → Monitor → Workbooks → "Merkezi Gözlemlenebilirlik Panosu"*). İçeriği:

- Servis özeti tablosu (istek, hata, hata %, ortalama ve P95 gecikme)
- Servis bazında **hata oranı** ve **istek sayısı** zaman grafikleri
- **Gecikme** P50 / P95 grafikleri
- **Anomali grafiği:** gerçek hata sayısı, beklenen değer ve anomali noktaları
- **Kaynak kullanımı:** CPU ve bellek (OpenTelemetry performans sayaçları) ile App Service/Functions platform metrikleri
- Servisler arası bağımlılık tablosu, son istisnalar, konteyner logları
- Tablo bazında **log hacmi** (maliyet takibi)

### 6.2 KQL sorguları

| Dosya | Açıklama |
|---|---|
| [`01_servis_ozeti.kql`](queries/01_servis_ozeti.kql) | Servis başına istek, hata %, P50/P95/P99 |
| [`02_hata_orani_zaman_serisi.kql`](queries/02_hata_orani_zaman_serisi.kql) | Dakikalık hata oranı grafiği |
| [`03_uctan_uca_iz.kql`](queries/03_uctan_uca_iz.kql) | Tek isteğin 3 servisteki yolculuğu |
| [`04_anomali_tespiti.kql`](queries/04_anomali_tespiti.kql) | `series_decompose_anomalies` + anomali grafiği |
| [`05_kaynak_kullanimi.kql`](queries/05_kaynak_kullanimi.kql) | CPU / bellek |
| [`06_loglar.kql`](queries/06_loglar.kql) | Tüm servislerin logları tek yerde |
| [`07_log_hacmi_maliyet.kql`](queries/07_log_hacmi_maliyet.kql) | Faturalanan log hacmi |
| [`08_bagimlilik_haritasi.kql`](queries/08_bagimlilik_haritasi.kql) | Application Map'in KQL karşılığı |

### 6.3 Anomali tespiti ve uyarılar

Uyarılar [`infra/modules/uyarilar.bicep`](infra/modules/uyarilar.bicep) ile kod olarak tanımlanır ve hepsi aynı **Action Group**'a (e-posta) bağlıdır:

| # | Kural | Yöntem | Not |
|---|---|---|---|
| A | **Failure Anomalies** (Akıllı Algılama) | Application Insights'ın ML modeli, başarısız istek oranındaki olağan dışı artışı bulur | Modelin öğrenmesi için birkaç gün trafik gerekebilir |
| B | **KQL anomali uyarısı** | Son 3 saatin 5 dakikalık hata serisinde `series_decompose_anomalies` (eşik 2,5) | Her 5 dk değerlendirilir, ön öğrenme gerektirmez, **demonun ana kuralı** |
| C | **Dinamik eşikli metrik uyarısı** | Azure Monitor'ün `requests/failed` metriği için geçmişten öğrendiği eşik | Orta hassasiyet, 2/2 periyot |
| D | Yedek statik eşik | 5 dk içinde hata oranı > %20 (en az 20 istek) | Modeller öğrenme aşamasındayken bile çalışır |

`series_decompose_anomalies` zaman serisini **mevsimsellik + trend + artık** bileşenlerine ayırır. Artık değeri, Tukey çit testine göre 2,5 eşiğinin dışında kalan noktalar anomali (+1 artış, −1 düşüş) olarak işaretlenir. Kural yalnızca **son 15 dakikadaki pozitif anomalileri** ve en az 5 hatalı isteği dikkate alır. Bu, tek tük hatalarda gereksiz uyarıyı önler.

### 6.4 Hata artışı demosu

```bash
# 30 dk normal trafik -> 10 dk %50 hata -> 10 dk normal trafik
python3 scripts/trafik_uretici.py --url https://<web-app>.azurewebsites.net --senaryo demo
```

## 7. Kurulum

### 7.1 Ön koşullar

- Azure for Students aboneliği (https://azure.microsoft.com/free/students)
- GitHub hesabı (kod + GitHub Actions + GHCR)
- Kurulum için **Azure Cloud Shell (Bash)** önerilir: `az`, Bicep, `git`, `zip`, `python3` hazır gelir.

### 7.2 Adımlar

1. **Depoyu GitHub'a gönderin.** `main` dalına her push'ta [`ci.yml`](.github/workflows/ci.yml) testleri çalıştırır ve `odeme-servisi` imajını `ghcr.io/<kullanici>/<depo>/odeme-servisi:latest` olarak yayınlar.
2. **İmajı herkese açık yapın:** GitHub → profil → *Packages* → `odeme-servisi` → *Package settings* → *Change visibility* → **Public**. Container Apps imajı kimlik bilgisi olmadan çekebilsin diye bu adım gerekir.
3. **Bölge seçimi:** Öğrenci aboneliklerinde izin verilen bölgeler kısıtlı olabilir. İzinli bölgeler şöyle görülür:
   ```bash
   az policy assignment list --query "[].parameters.listOfAllowedLocations.value" -o tsv
   ```
   Varsayılan bölge `austriaeast`'tir. Bu projenin öğrenci aboneliğinde yalnızca 5 bölgeye izin verildi (denmarkeast, uaenorth, switzerlandnorth, austriaeast, belgiumcentral). switzerlandnorth'ta F1 App Service kotası 0, uaenorth'ta Flex Consumption kapalı olduğundan austriaeast seçildi. Gerekirse `export KONUM=<bolge>` ile değiştirin (Flex Consumption'ın o bölgede olması gerekir).
4. **Cloud Shell'de kurulum:**
   ```bash
   git clone https://github.com/<kullanici>/bulut-gozlemlenebilirlik.git
   cd bulut-gozlemlenebilirlik
   export ALARM_EPOSTA="ornek@ogrenci.edu.tr"
   export ODEME_IMAJI="ghcr.io/<kullanici>/bulut-gozlemlenebilirlik/odeme-servisi:latest"
   ./scripts/deploy.sh
   ```
   Betik sırasıyla kaynak sağlayıcılarını kaydeder, Bicep ile altyapıyı kurar, fonksiyon ve web kodunu yükler, fonksiyon anahtarını API'ye tanıtır ve bir duman testi yapar.
5. **Bütçe uyarısı:**
   ```bash
   az deployment sub create -l austriaeast -f infra/butce.bicep -p alarmEposta="$ALARM_EPOSTA" aylikTutar=10
   ```
   Öğrenci aboneliği bu API'yi desteklemezse portaldan oluşturun: *Cost Management → Budgets → Add* → 10 USD, %50/%80 gerçekleşen ve %100 tahmini eşik uyarıları.
6. **Action Group e-postasını onaylayın:** Azure'dan gelen "You've been added to an Azure Monitor action group" e-postasını kontrol edin.
7. **Trafik üretin:** `python3 scripts/trafik_uretici.py --url <webAppUrl> --senaryo demo`

### 7.3 Yerel geliştirme ve testler

```bash
# Birim testleri (her servis kendi klasöründe)
cd services/siparis-api && pip install -r requirements-dev.txt && pytest -q

# Yerel çalıştırma + Jaeger ile iz görüntüleme
docker compose up --build              # http://localhost:8000, Jaeger: http://localhost:16686
cd services/stok-fonksiyonu && func start   # Azure Functions Core Tools ile
```

Bağlantı dizesi yokken kod otomatik olarak yerel moda geçer. İzler OTLP ile Jaeger'a gider, kodda değişiklik gerekmez.

## 8. Sonuçlar

> Ölçümler 17 Aralık 2026'da Azure'da (austriaeast) yapılan demo koşusundan alınmıştır. Trafik Cloud Shell'den `scripts/trafik_uretici.py --senaryo demo --isinma 1200 --patlama-suresi 600 --toparlanma 600` ile üretildi (~2 istek/sn). Sayılar [`scripts/sonuclari_olc.sh`](scripts/sonuclari_olc.sh) betiğinin ve aynı KQL sorgularının çıktısıdır. Saatler UTC'dir (TSİ = UTC+3).

### 8.1 Normal trafik (ısınma evresi, 11:27–11:45 UTC)

| Servis | İstek | Hata % | Ortalama (ms) | P50 (ms) | P95 (ms) |
|---|---|---|---|---|---|
| siparis-api (App Service F1) | 1929 | 2,28 | 615,9 | 265,6 | 2131,5 |
| stok-fonksiyonu (Functions Flex) | 2111 | 0 | 68,7 | 65,7 | 102,9 |
| odeme-servisi (Container Apps) | 1898 | 1,05 | 77,7 | 78,7 | 119,0 |

- siparis-api'deki ~%1–2 hata, bilinçli eklenen `TEMEL_HATA_ORANI=0.01` taban hatası ile ödeme servisinin taban hatasının yukarı yayılmasıdır.
- siparis-api'nin yüksek P95 değeri, ücretsiz F1 planının paylaşımlı CPU'su ve tek gunicorn işçisi nedeniyle isteklerin kuyrukta beklemesinden kaynaklanır; aşağı akış servisleri (stok ~66 ms, ödeme ~79 ms medyan) hızlıdır. Uçtan uca işlem ekranında bu fark açıkça görülür. B1 planına geçmek bu gecikmeyi düşürür ama ücretlidir.

### 8.2 Hata patlaması (%50 hata enjeksiyonu, ~11:46–11:56 UTC)

siparis-api'nin 5 dakikalık hata oranı: 11:40 → %1,3 · **11:45 → %20,8 · 11:50 → %53,0 · 11:55 → %26,9** · 12:00 → %1,9 · 12:05 → %0,8.

Patlama süresince (11:46–11:57) hata oranı: siparis-api %45,7, stok-fonksiyonu %18,0, odeme-servisi %20,5.

| Ölçüt | Değer |
|---|---|
| Patlama başlangıcı | ~11:46 UTC (14:46 TSİ) |
| KQL anomali uyarısı (`hata-artisi-anomalisi-kql`) | 11:51:26 UTC → **~5,5 dk** |
| Statik eşik uyarısı (`yuksek-hata-orani-esik`, >%20 / 5 dk) | 11:52:06 UTC → **~6 dk** (11:57'de tekrar) |
| E-posta | İlk koşuda Action Group e-posta adresi henüz doğrulanmadığı için e-posta gitmedi. Adres doğrulandıktan sonra 12:21 UTC'de başlatılan 10 dakikalık ikinci patlamada KQL anomali uyarısı **12:26:26 UTC**'de (~5 dk) tetiklendi ve 3 uyarı e-postası geldi (Ek 6) |
| Tetiklenmeyen kurallar | Akıllı algılama (Failure Anomalies) ve dinamik eşik: ikisi de birkaç günlük geçmiş veriyle öğrenir, aynı gün kurulan sistemde tetiklenmemesi beklenen durumdur |

**Yanlış alarm gözlemi:** KQL anomali kuralı 11:31'de de bir kez tetiklendi. Bu anda geçmiş pencere neredeyse boştu (sistem yeni kurulmuştu) ve duman testindeki bilinçli hata enjeksiyonları az sayıdaki istek içinde yüksek oran oluşturdu. Gerçek kullanımda kurala "en az N istek" koşulu eklemek veya ilk saatleri dışlamak bu tür alarmları azaltır.

### 8.3 Dağıtık iz

- Ölçüm penceresindeki 4912 işlemin (OperationId) **3564'ü üç servisin üçünde de** istek kaydı içeriyor; yani W3C `traceparent` App Service → Functions → Container Apps zincirinde korunuyor. Geri kalanlar, stok ya da ödeme adımında hata enjeksiyonuyla erken kesilen veya yalnızca sağlık kontrolü olan isteklerdir.
- Uçtan uca işlem ekranında bir siparişin 3 servisteki süre dağılımı: Ek 3 ekran görüntüsü.
- Soğuk başlatma süreleri bu koşuda ayrıca ölçülmedi.

## 9. Maliyet ve log saklama analizi

### 9.1 Proje maliyeti (tahmini)

Fiyatlar Azure Retail Prices API'den alınmıştır (Austria East, USD, Aralık 2026; arşiv ve Basic Logs için Sweden Central fiyatı).

| Kalem | Kullanım | Tahmini aylık |
|---|---|---|
| App Service F1 | 1 uygulama | 0 $ |
| Functions Flex Consumption | ücretsiz kota içinde | ~0 $ |
| Container Apps (tüketim) | 0 replikaya ölçekleniyor, ücretsiz kota içinde | ~0 $ |
| Log Analytics alımı | < 5 GB/ay (ilk 5 GB ücretsiz; sonrası 2,99 $/GB) | 0 $ |
| Log saklama | 30 gün (31 gün ücretsiz) | 0 $ |
| Log uyarı kuralları | 2 kural × 5 dk sıklık (1,50 $/kural/ay) | ~3,00 $ |
| Metrik uyarısı (dinamik eşik) | 1 zaman serisi (ilk 10 ücretsiz) | ~0,10 $ |
| Akıllı algılama, Action Group e-posta | 1.000 e-posta/ay ücretsiz | 0 $ |
| Storage (fonksiyon paketi) | birkaç MB | < 0,10 $ |
| **Toplam** | | **≈ 3–4 $/ay** (yalnızca açık kalınan günler kadar) |

Maliyet güvenlikleri: Log Analytics'te **günlük 0,5 GB alım üst sınırı**, aboneliğe **10 $ bütçe uyarısı**, Container Apps'in **0 replikaya** inmesi, proje bitince [`temizlik.sh`](scripts/temizlik.sh).

### 9.2 Log saklama süresinin maliyete etkisi

Log maliyeti iki kalemden oluşur:

1. **Alım (ingestion):** GB başına bir kez ödenir (2,99 $/GB, ilk 5 GB/ay ücretsiz). Saklama süresinden **bağımsızdır**.
2. **Saklama (retention):** İlk 31 gün ücretsizdir (Application Insights verisi için 90 gün). Sonrası etkileşimli katmanda 0,13 $/GB/ay, uzun süreli (arşiv) katmanda 0,0258 $/GB/ay. Sabit günlük hacimde depolanan veri `günlük_GB × (saklama_günü − ücretsiz_gün)` olduğundan maliyet saklama süresiyle **doğrusal** artar.

[`scripts/log_saklama_maliyeti.py`](scripts/log_saklama_maliyeti.py) ile hesaplanan örnekler (aylık, USD):

**Bu proje (≈ 0,05 GB/gün):**

| Saklama | Alım | Saklama | Toplam |
|---|---|---|---|
| 30 gün | 0,00 | 0,00 | **0,00** |
| 90 gün | 0,00 | 0,38 | **0,38** |
| 365 gün | 0,00 | 2,17 | **2,17** |
| 730 gün | 0,00 | 4,54 | **4,54** |

**Orta ölçekli bir sistem (2 GB/gün):**

| Saklama | Etkileşimli katman | Uzun süreli (arşiv) katman |
|---|---|---|
| 30 gün | 166,84 | 166,84 |
| 90 gün | 182,18 | 169,89 |
| 365 gün | 253,68 | 184,08 |
| 730 gün | 348,58 | 202,91 |

**Çıkarımlar:**
- Küçük hacimde (bu proje) saklama süresi neredeyse hiç maliyet oluşturmaz. Asıl kalem **alımdır** ve ilk 5 GB ücretsiz olduğu için sıfırdır.
- 2 GB/gün hacimde 30 → 365 gün saklamaya geçmek aylık maliyeti **%52** artırır. Eski logları arşiv katmanına taşımak bu artışı **%10**'a düşürür.
- Maliyeti düşürmenin en etkili yolu **daha az log almaktır:** örnekleme (sampling), DEBUG loglarını kapatma, sadece gereken tabloları toplama, sık sorgulanmayan tablolar için *Basic Logs* (0,645 $/GB).
- Öneri: operasyonel loglar 30 gün etkileşimli, denetim/uyum gerektirenler uzun süreli arşivde tutulmalı.

Gerçek günlük hacim [`07_log_hacmi_maliyet.kql`](queries/07_log_hacmi_maliyet.kql) ile ölçülüp betiğe `--gunluk-gb` olarak verilir.

## 10. Güvenlik

- **Yönetilen kimlik:** Function App, depolama hesabına anahtarsız erişir (`allowSharedKeyAccess: false` + RBAC rolleri).
- **Fonksiyon anahtarı:** `stok-fonksiyonu` `AuthLevel.FUNCTION` ile korunur. Anahtarı yalnızca `siparis-api` bilir (uygulama ayarı).
- **Gizli değerler:** Application Insights bağlantı dizesi Container Apps'te *secret* olarak saklanır. Depoda hiçbir gizli değer yoktur.
- **Taşıma güvenliği:** Tüm uç noktalar yalnızca HTTPS, en az TLS 1.2, FTP kapalı.
- **Konteyner:** root olmayan kullanıcı ile çalışır, `python:3.12-slim` taban imaj.
- **Log erişimi:** Çalışma alanında kaynak bazlı erişim (`enableLogAccessUsingOnlyResourcePermissions`).

## 11. Kaynakların temizlenmesi

Proje değerlendirmesi bitince **tüm kaynaklar silinmelidir:**

```bash
./scripts/temizlik.sh
```

Betik silinecek kaynakları listeler ve onay ister. Log Analytics çalışma alanını kalıcı olarak (`--force`) siler, kaynak grubunu siler ve isteğe bağlı olarak bütçeyi kaldırır. Portal karşılığı: *Resource groups → rg-gozlemlenebilirlik → Delete resource group*. Son kontrol için `az group list -o table` çalıştırılır ve *Cost Management → Cost analysis*'te birkaç gün sonra yeni harcama oluşmadığı doğrulanır. GHCR imajı ücretsizdir, istenirse GitHub Packages'tan silinebilir.

## 12. Sınırlamalar ve geliştirme fikirleri

- **Akıllı Algılama ve dinamik eşik** geçmiş veriye ihtiyaç duyar. Kısa süreli bir demoda en güvenilir kural KQL anomali kuralıdır (B).
- App Service F1 planında günlük **60 dakika CPU kotası** ve Always On yoktur. Uzun yük testleri için B1'e geçilebilir (`appServiceSku=B1`, ücretli).
- Uyarı gecikmesi = telemetri alım gecikmesi (1–3 dk) + değerlendirme aralığı (5 dk).
- Geliştirme fikirleri: Teams/Slack bildirimi (Logic App veya Teams Workflows webhook), **Azure Monitor Availability (URL ping) testi**, OpenTelemetry Collector ile çoklu hedefe gönderim, örnekleme (sampling) ile maliyet optimizasyonu, GitHub Actions'tan OIDC ile otomatik dağıtım.

## 13. Ekler: konsol ekran görüntüleri ve harcama özeti

Tüm ekran görüntüleri 17 Aralık 2026'da Azure portalından alınmıştır ve [`docs/ekran-goruntuleri/`](docs/ekran-goruntuleri/) klasöründedir. Saatler portalda yerel saattir (TSİ).

**1. Kaynak grubu ve kaynak listesi**

![Kaynak grubu](docs/ekran-goruntuleri/01-kaynak-grubu.jpg)

**2. Application Map: siparis-api → stok-fonksiyonu ve odeme-servisi** (hata patlaması sırasında kırmızı oklar)

![Application Map](docs/ekran-goruntuleri/02-application-map.jpg)

**3. Uçtan uca işlem: başarılı sipariş** (App Service → Functions → Container Apps, tek işlem kimliği)

![Başarılı uçtan uca işlem](docs/ekran-goruntuleri/03-uctan-uca-basarili.jpg)

**4. Uçtan uca işlem: hatalı sipariş** (ödeme servisinde `OdemeHatasi`, hata yukarı yayılıyor)

![Hatalı uçtan uca işlem](docs/ekran-goruntuleri/04-uctan-uca-hatali.jpg)

**5. Workbook panosu: hata oranı, istek sayısı ve kaynak kullanımı** (14:46 ve 15:21'deki iki patlama görülüyor)

![Pano: hata oranı](docs/ekran-goruntuleri/05-pano.jpg)
![Pano: istek sayısı ve gecikme](docs/ekran-goruntuleri/05b-pano-istek-gecikme.jpg)
![Pano: işlemci kullanımı](docs/ekran-goruntuleri/05c-pano-kaynak-kullanimi.jpg)

**6. Log Analytics'te anomali sorgusu** (`series_decompose_anomalies`, gerçek ve beklenen başarısız istek)

![KQL anomali](docs/ekran-goruntuleri/06-kql-anomali.jpg)

**7. Tetiklenen uyarılar (Azure Monitor → Uyarılar)**

![Tetiklenen uyarılar](docs/ekran-goruntuleri/07-uyari-tetiklendi.jpg)

**8. Gelen uyarı e-postası**

![Uyarı e-postası](docs/ekran-goruntuleri/08-uyari-eposta.png)
![Uyarı e-postasındaki KQL sorgusu ve boyutlar](docs/ekran-goruntuleri/08b-uyari-eposta-sorgu.png)

Patlama bitince uyarı kendiliğinden kapandı ve "Resolved" e-postası geldi (12:42 UTC, stok-fonksiyonu boyutu). Böylece uyarının tetiklenme → çözülme döngüsü tamamlanmış oldu:

![Uyarı çözüldü e-postası](docs/ekran-goruntuleri/08c-uyari-cozuldu-eposta.png)
![Çözüldü e-postasındaki sorgu ve boyutlar](docs/ekran-goruntuleri/08d-uyari-cozuldu-sorgu.png)

**9. Live Metrics** (trafik üretilirken)

![Live Metrics](docs/ekran-goruntuleri/09-live-metrics.jpg)

**10. Bütçe** (aylık 10 USD, harcama 0,00 USD)

![Bütçe](docs/ekran-goruntuleri/10-butce.jpg)

**10b. Maliyet analizi** (22 Aralık 2026, aralık ayı birikmiş maliyet, 10 USD bütçe çizgisiyle)

![Maliyet analizi](docs/ekran-goruntuleri/11-maliyet-analizi.jpg)

**11. GitHub Actions: başarılı CI çalışmaları**

![GitHub Actions](docs/ekran-goruntuleri/12-github-actions.jpg)

**12. Log Analytics alım hacmi (son 24 saat, tablo bazında)**

![Log hacmi](docs/ekran-goruntuleri/13-log-hacmi.jpg)

**Harcama özeti:** Tüm kaynaklar Azure for Students aboneliğinde ücretsiz veya tüketim katmanlarında çalıştı: App Service F1, Functions Flex ve Container Apps aylık ücretsiz kotaları, Log Analytics'te ilk 5 GB ücretsiz. Cost analysis ekranına göre 17–22 Aralık arasındaki **gerçek toplam harcama 0,98 USD**'dir (22 Aralık itibarıyla, öğrenci kredisinden düşülür):

| Servis | Maliyet (USD) |
|---|---|
| Azure Monitor | 0,51 |
| Functions (Flex Consumption) | 0,46 |
| Storage | <0,01 |
| Azure App Service (F1) | 0,00 |
| Bandwidth | 0,00 |
| **Toplam** | **0,98** |

Harcamanın 0,96 USD'si Austria East bölgesinde, tamamı `rg-gozlemlenebilirlik` kaynak grubundadır. Demo günü Log Analytics'e alınan faturalanabilir veri yaklaşık **170 MB**'tır (en büyük paylar AppTraces ~78 MB ve AppDependencies ~34 MB), yani ücretsiz 5 GB kotasının yaklaşık %3'ü. Bu nedenle Azure Monitor maliyetinin büyük kısmının log alımından değil, 5 dakikada bir çalışan log tabanlı uyarı kurallarından geldiği düşünülmektedir. Yaklaşık 6 günde 0,98 USD, ayda 4–5 USD'ye karşılık gelir; bu, 9. bölümdeki 3–4 USD/ay tahminiyle aynı büyüklüktedir. Aboneliğe 10 USD aylık bütçe ve %50/%80/%100 e-posta bildirimleri tanımlıdır (`butce-gozlemlenebilirlik`); harcama bütçenin yaklaşık %10'unda kaldı. Kaynaklar açık kaldıkça bu tutar küçük miktarlarda artmaya devam eder, bu yüzden değerlendirme sonrası `scripts/temizlik.sh` ile silinmelidir.

## 14. Yapay zekâ kullanım beyanı

Bu projede **Claude (Anthropic)** yapay zekâ asistanı kullanılmıştır. Claude, Claude Code ortamında ve tarayıcı eklentisi üzerinden öğrencinin oturum açtığı Azure portalında ve GitHub hesabında çalışmıştır. Kullanım kapsamı aşağıdadır.

**Claude'un yaptığı işler**

- Tüm kaynak kod: üç servisin Python kodu (FastAPI web servisi, Azure Functions, Container Apps ödeme servisi) ve OpenTelemetry enstrümantasyonu.
- Bicep altyapı kodu, KQL sorguları, kurulum, trafik üretme, ölçüm ve temizlik betikleri, GitHub Actions CI tanımı.
- Mimari diyagram ile bu README raporunun ve maliyet analizinin yazılması.
- Azure'a kurulum: kaynakların Cloud Shell'den oluşturulması, uyarı kuralları, Action Group ve bütçe tanımı, kurulum hatalarının giderilmesi.
- Test ve demo trafiğinin çalıştırılması, ölçümlerin alınması ve sonuçların yorumlanması.
- Konsol ekran görüntülerinin çoğunun alınması.
- Commit'lerin öğrencinin GitHub hesabına gönderilmesi.
- Demo videosu için anlatım senaryosunun hazırlanması ve kayıt sırasında gösterilecek sayfaların açılması.

**Öğrencinin yaptığı işler**

- Proje konusunun seçilmesi, ders gereksinimlerinin iletilmesi ve çalışmanın yönlendirilmesi.
- GitHub deposunun ve Azure for Students hesabının oluşturulması. Tüm oturum açma, parola ve doğrulama adımları.
- Deponun ve konteyner imajının herkese açık olmasına onay verilmesi.
- Uyarı e-posta adresinin doğrulanması, uyarı e-postalarının alınıp ekran görüntülerinin çekilmesi.
- Demo videosunun kaydedilmesi ve kendi sesiyle anlatılması.
- Proje kodunun okunması ve öğrencinin kendisi tarafından çalıştırılıp denenmesi.
