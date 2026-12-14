# 🧭 Kocaeli / İzmit Akıllı Yürüyüş Rota Planlayıcı

[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Streamlit](https://img.shields.io/badge/Streamlit-Web%20UI-FF4B4B?logo=streamlit&logoColor=white)](https://streamlit.io/)
[![Ücretsiz Çalışma](https://img.shields.io/badge/%C3%9Ccretsiz-API%20Anahtars%C4%B1z-087e8b.svg)](#)

**Kocaeli / İzmit** (İzmit Eski Gar, Kültür Tepesi, Tarihi Çarşı, Yürüyüş Yolu ve SEKA Sahil hattı) için geliştirilmiş, **%100 ücretsiz çalışan** yürüyüş rotası planlama web uygulaması ve MCP araç sunucusu.

> **Temel Mühendislik İlkesi:** Rotanın sırasını (TSP), yürüme sürelerini, mesafeleri, açılış saati denetimini ve saat çizelgesini **yalnızca deterministik Python kodu** hesaplar; dil modeli hiçbir zaman matematik yapmaz veya katalog dışı mekan uydurmaz.

---

## ✨ Öne Çıkan Özellikler

- **Doğal Dil & Form ile Planlama**: Türkçe serbest metni Pydantic JSON şemasına ayrıştırır. Hiçbir API anahtarı olmadan yerel modda `%100` çalışır; isteğe bağlı olarak ücretsiz **Google Gemini**, **Groq** veya yerel **Ollama** bağlanabilir.
- **Kesin En Kısa Yürüyüş Sırası (TSP)**: 1–7 durakta tam permütasyon (İzmit 5 mekan testi: kesin **49 dk**), 8–12 durakta Held-Karp Dinamik Programlama (`rota_motoru.py`).
- **Açılış Saati Dürüstlüğü**: Pazartesi kapalı müzeler plana alınmaz. OpenStreetMap'te açılış saati kayıtlı olmayan yerler için saat uydurulmaz; *"açılış saati bilinmiyor"* uyarısı gösterilir. Güne sığmayan yerler ayrıca listelenir.
- **≤ 10 Dakika Öğle Yemeği Önerisi**: Öğle molasına denk gelen duraktan en çok 10 dakika yürüme mesafesindeki gerçek İzmit restoranlarından mutfak tercihine uygun 2–3 seçenek önerilir.
- **Etkileşimli Harita (Leaflet + OpenStreetMap / Voyager / Uydu + PyDeck)**: Numaralı duraklar, yürüyüş rotası çizgisi, alternatif restoran pinleri ve internetsiz ortamlar için otomatik **çevrimdışı vektör SVG yedeği**.
- **Kaynaklı RAG Rehberi**: Vikipedi & Wikivoyage İzmit korpusu üzerinde yerel TF-IDF arama (`Recall@1 = %100`, kapsam dışı sorularda `%0` uydurma).
- **Ek Hedefler**:
  - 1–3 günlük çok günlük plan (hiçbir mekan iki gün tekrar etmez)
  - Alternatif plan (*"daha az müze, daha çok park"*, durak çıkarma)
  - Tamamlandı işaretleme ve kalan saatleri güncelleme
  - Gün ortasında mevcut konum ve saatten yeniden planlama
  - Yerel SQLite hesap/kayıtlı geziler, yanıt önbelleği ve günlük kota koruması
  - Standart **MCP (Model Context Protocol)** sunucusu (`mcp_sunucu.py`)

---

## 🏗️ Sistem Mimarisi

```mermaid
flowchart LR
    U["Kullanıcı İsteği (Türkçe)"] --> P["İstek Ayrıştırma (Pydantic JSON)"]
    P --> R["Deterministik Rota Motoru (TSP + Açılış Saati + Öğle ≤10 dk)"]
    D["veri/mekanlar.json\nİzmit Kataloğu + Yaya Matrisi"] --> R
    R --> RAG["Yerel TF-IDF RAG\n(Vikipedi & Wikivoyage)"]
    RAG --> V["9 Otomatik Kod Kontrolü"]
    V --> UI["Streamlit Arayüzü + Leaflet/OSM & PyDeck Harita"]
    R <--> MCP["mcp_sunucu.py\n(Antigravity / MCP İstemcileri)"]
```

---

## 🚀 Hızlı Başlangıç

```bash
pip install -r requirements.txt
streamlit run app.py
```

İsteğe bağlı ücretsiz LLM bağlantısı (Gemini / Groq / Ollama) için:
```bash
copy .env.example .env
# .env dosyasını açıp yalnızca kullanmak istediğiniz ücretsiz anahtarı girin
```

---

## 🧪 Otomatik Sınama (20 Altın İstek + 9 Kontrol + RAG)

```bash
python -m pytest testler/ -v
```

| Test Grubu | Kapsam |
| :--- | :--- |
| `testler/test_altin_set.py` | 20 farklı İzmit senaryosunda `0` kapalı mekan, `0` uydurma mekan doğrulaması |
| `testler/test_kod_kontrolleri.py` | 5 mekan kesin TSP (49 dk) + 9 otomatik kontrol + harita XSS + gizlilik denetimi + Streamlit `AppTest` |
| `testler/test_rag_basarisi.py` | Arama (`Recall@1`, `Recall@3`, `MRR`) ve kapsam dışı reddetme (`%100`) ölçümü |

---

## 🔒 Güvenlik ve Gizlilik

- `.env`, yerel veritabanı (`veri/uygulama.db`), önbellekler ve indeks dosyaları `.gitignore` ile hariç tutulur.
- Kullanıcı şifreleri PBKDF2-HMAC-SHA256 (200.000 tur + rastgele tuz) ile saklanır; e-posta adresleri hiçbir zaman dil modeline gönderilmez.
- API anahtarları URL sorgu parametresine değil yalnızca HTTP başlıklarına (`x-goog-api-key` / `Authorization`) yazılır.
- Tüm harita ve arayüz çıktıları XSS koruması için `html.escape` kaçışından geçirilir.

---

## 📄 Telif Hakkı

**Tüm hakları saklıdır (All Rights Reserved).** Bu depo yalnızca inceleme ve portföy sergileme amaçlı olarak paylaşılmaktadır. Proje sahibinin yazılı izni olmadan kodlar kopyalanamaz, değiştirilemez, dağıtılamaz veya başka projelerde kullanılamaz.
