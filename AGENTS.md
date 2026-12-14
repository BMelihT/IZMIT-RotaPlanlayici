# AGENTS.md — Antigravity & Ajan Kılavuzu

## Proje Özeti
**Kocaeli / İzmit** için yürüyerek gezi planı çıkaran, %100 ücretsiz ajan tabanlı web uygulaması.

## Mimari ve Değişmez Kurallar
1. **Deterministik Hesaplama**: Rotanın sırasını (TSP / Held-Karp DP), yürüme sürelerini, mesafeleri ve saat çizelgesini **yalnızca kod (`rota_motoru.py`)** hesaplar; dil modeline matematik veya sıralama bırakılmaz.
2. **Sıfır Uydurma Mekan**: Önerilen her gezi durağı ve restoran `veri/mekanlar.json` kataloğundaki doğrulanmış İzmit kayıtlarından seçilir.
3. **Açılış Saati Dürüstlüğü**: OpenStreetMap üzerinde açılış saati kayıtlı olmayan mekanlar için saat uydurulmaz; `"açılış saati bilinmiyor"` uyarısı gösterilir.
4. **Ücretsiz Uyumluluk**: Uygulama hiçbir ücretli API gerektirmez. Anahtarsız `yerel` mod varsayılandır; isteğe bağlı olarak ücretsiz Google Gemini AI Studio, ücretsiz Groq veya yerel Ollama desteklenir.
5. **Veri Güvenliği ve Gizlilik**:
   - Kullanıcı e-postası yalnızca yerel giriş/kayıt için kullanılır; hiçbir zaman dil modeline gönderilmez.
   - API anahtarları URL sorgu dizgesinde değil yalnızca HTTP başlığında (`x-goog-api-key` / `Authorization`) taşınır.
   - `.env`, `*.db` ve yerel önbellek dosyaları `.gitignore` ile depodan hariç tutulur.

## Doğrulama Komutu
```bash
python -m pytest testler/ -v
```
