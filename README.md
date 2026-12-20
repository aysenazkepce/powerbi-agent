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
