---
name: sehir-verisi-indir
description: Gebze, Darıca veya yeni bir bölge için OpenStreetMap Overpass ve açık kaynak OSRM kullanarak yerel mekan listesi ve yürüme matrisi oluşturur.
---

# Bölge Verisi İndirme ve Önbellekleme Akışı
1. Overpass API üzerinden seçilen bölgenin koordinat çevresindeki müze, tarihi yapı, cami, park/sahil ve restoran/kafe noktalarını sorgula.
2. Açılış saati (`opening_hours`) kaydı bulunmayan mekanları `null` bırak; kesinlikle saat uydurma.
3. Kategori eşlemesini `veri/kategori_sureleri.json` ile uyumlu hale getir.
4. Açık kaynak OSRM `foot` profiliyle çiftler arası yürüme sürelerini (dk) ve mesafelerini (m) indirip `veri/mekanlar.json` içine kaydet.
5. Vikipedi / Wikivoyage özetlerini kaynak URL ile bilgi tabanına ekle ve RAG indeksini güncelle.
