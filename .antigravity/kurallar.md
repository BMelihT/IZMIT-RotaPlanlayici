# Antigravity Kod ve Güvenlik Denetim Kuralları

1. **Matematik ve Sıralama Ayrımı**: `llm_orkestrasyon.py` içinde saat toplama veya TSP sıralaması LLM'e bırakılmaz.
2. **Sıfır Veri Sızıntısı**: Depoda hiçbir API anahtarı, `.env`, yerel `.db` veritabanı veya kişisel bilgisayar yolu bulunmamalıdır.
3. **XSS ve Enjeksiyon Koruması**: Arayüzde gömülen tüm metinler `html.escape` ile temizlenmeli, SQL sorguları parametreli (`?`) olmalıdır.
4. **Sınama**: `python -m pytest testler/ -v` çalıştırıldığında 20 Gebze-Darıca altın isteği, 9 kod kontrolü ve RAG metrikleri eksiksiz geçmelidir.
