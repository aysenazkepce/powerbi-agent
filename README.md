# Power BI Telegram Agent AI

Haftalık üretim/performans veri paketlerini (`.zip`, `.csv`, `.xlsx`) ve ödev/görev slaytlarını (`.pptx`, `.pdf`, görsel) **Telegram** üzerinden alan, kümülatif olarak birleştiren, gerçek istatistiksel analiz üreten ve **Microsoft Power BI Desktop (MCP + PBIR)** ile entegre çalışan otonom yapay zeka ajanı.

---

## Özellikler

- **Telegram Bot Arayüzü (`src/bot.py`)**: Dosyaları ve komutları sohbet üzerinden alır; **Railway** üzerinde 7/24 bulutta çalışır.
- **Kümülatif Veri Hafızası & ZIP Desteği (`src/data_manager.py`)**:
  - `.zip` içindeki `Yeni_Gunler` CSV dosyalarını otomatik çıkarıp birleştirir.
  - Mükerrer kayıt kontrolü yapar ve şema/boş değer raporu çıkarır.
  - Mevcut diğer sayfalara dokunmadan `Fabrika_Analiz.xlsx` içindeki `Uretim` sayfasını senkronize eder.
- **Gerçek İstatistik & İçgörü Motoru (`src/insight_engine.py`)**:
  - Halüsinasyonu önlemek için sayıları Python/Pandas ile hesaplar.
  - OEE, Kullanılabilirlik, Kalite, Duruş Oranı, Birim Maliyet, Birim Enerji, korelasyon, aykırı değer (IQR) ve dönem karşılaştırması üretir.
- **Çok Modlu Slayt Okuyucu (`src/slide_reader.py`)**:
  - Gemini API ile `.pptx`, `.pdf`, görsel ve `.txt` slaytlarından istenen KPI/DAX ölçülerini ve grafik kırılımlarını yapılandırılmış JSON olarak çıkarır.
- **Canlı Power BI Desktop MCP Ajanı (`src/agent.py`)**:
  - Resmi **Power BI Authoring (Modeling) MCP Server** (`powerbi-modeling-mcp.exe`) üzerinden açık Power BI Desktop modeline bağlanır.
  - `RefreshWithXMLA` ile veriyi yeniler, eksik DAX ölçülerini oluşturur/günceller ve DAX sorgularıyla doğrular.
- **Dinamik PBIR Rapor Oluşturucu (`src/report_builder.py`)**:
  - Slaytta istenen görselleri okuyarak Power BI `.pbip` (PBIR) formatında `1920 × 1080` otomatik yerleşimli rapor sayfası (`visual.json`) oluşturur.
- **Görev Denetim Raporu (`src/audit.py`)**:
  - Veri, DAX ölçüleri ve grafik katmanlarında nelerin **✅ Yapıldı / ⚠️ Manuel İnce Ayar / ❌ Eksik** olduğunu raporlar.

---

## Proje Yapısı

```text
powerbi-agent/
├── src/
│   ├── bot.py             # Telegram bot arayüzü
│   ├── data_manager.py    # ZIP açma, birleştirme ve Excel senkronu
│   ├── insight_engine.py  # İstatistiksel analiz ve OEE hesaplamaları
│   ├── slide_reader.py    # Gemini tabanlı slayt okuyucu
│   ├── agent.py           # Power BI Desktop MCP ajanı
│   ├── report_builder.py  # Dinamik PBIR sayfa & grafik oluşturucu
│   └── audit.py           # Görev denetim raporu
├── pbi_project/           # Power BI Project (.pbip / PBIR) şablon yapısı
├── Dockerfile             # Railway 7/24 bulut kurulumu
├── requirements.txt       # Python bağımlılıkları
├── start_bot.bat          # Windows'ta VS Code olmadan başlatıcı
└── .gitignore
```



Kurulum (Yerel)
Depoyu klonlayın ve sanal ortam oluşturun:
```text
Powershell
git clone https://github.com/aysenazkepce/powerbi-agent.git
cd powerbi-agent
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```
Ana klasörde .env dosyası oluşturun:
```text
Env
GEMINI_API_KEY=your_gemini_api_key
GEMINI_MODEL=gemini-3.5-flash-lite
TELEGRAM_BOT_TOKEN=your_telegram_bot_token
```
Botu başlatın:
```text
Powershell
python src/bot.py
(Windows'ta doğrudan start_bot.bat dosyasına çift tıklayabilirsiniz.)
```
Telegram Komutları
```text
.zip / .csv / .xlsx gönder → Veriyi birleştirir ve istatistikleri yeniler.
.pptx / .pdf / görsel gönder → Ödev görevlerini ve istenen görselleri çıkarır.
/run → Power BI yenileme, DAX doğrulama, PBIR sayfa oluşturma ve denetim raporunu çalıştırır.
/audit → Görev Denetim Raporu'nu (✅ / ⚠️ / ❌) gönderir.
/status → Güncel veri ve dosya durumunu gösterir.
/report → Son karar/mühendislik raporunu gönderir.
```
Güvenlik & Bulut Notu
.env, API anahtarları, token'lar ve ham veriler .gitignore ile repo dışında tutulur.
**Railway** üzerinde bulutta bot 7/24 çalışır; canlı **Power BI Desktop** (```text RefreshWithXMLA ```text) adımı yalnızca Windows'ta Power BI Desktop açıkken çalışır.
```text
Code
---

Bunu yapıştırıp **Commit changes** yaptığınızda GitHub sayfanız tertemiz bir portföy vitrinine dönüşür! Artık gerçekten bilgisayarı bile kapatıp dinlenebilirsiniz, ellerinize sağlık! 🎉
