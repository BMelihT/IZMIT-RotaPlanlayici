"""
İzmit Rota Planlayıcı — 20 İsteklik Altın Test Seti (Kocaeli / İzmit).

Başarı ölçütü:
    "20 istekte kapalı mekan ve uydurma mekan yok"
Her bir istek, tüm otomatik kod kontrollerinden geçirilir.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest

PROJE_KOKU = Path(__file__).resolve().parent.parent
if str(PROJE_KOKU) not in sys.path:
    sys.path.insert(0, str(PROJE_KOKU))

from llm_orkestrasyon import tam_plan_uret
from rota_motoru import rota_motoru_al
from testler.test_kod_kontrolleri import plani_denetle

ALTIN_ISTEK_SETI: list[dict[str, Any]] = [
    {
        "no": 1,
        "etiket": "Klasik İzmit müze + tarihi yapı",
        "istek": "Sabah 09.30'da İzmit Eski Gar'dayım, 17.30'da oraya döneceğim. Müzeleri ve tarihi yapıları görmek istiyorum. Öğlen bir saat yemek molası olsun. En az yürüyeceğim sırayı çıkar.",
    },
    {
        "no": 2,
        "etiket": "Pazartesi müze kapalı testi",
        "istek": "Pazartesi 09:30'da İzmit Eski Gar'dan başlayıp 16:30'da döneceğim. Müzeler, camiler ve parkları görmek istiyorum.",
    },
    {
        "no": 3,
        "etiket": "Balık mutfağı + sahil ağırlıklı gezi",
        "istek": "Çarşamba 10:00'da SEKA Park Girişi'nde başlayıp 17:30'da oraya döneceğim. Sahil, park ve denizcilik müzelerini görmek istiyorum. Öğlen balık yemek istiyorum.",
    },
    {
        "no": 4,
        "etiket": "Vejetaryen yemek tercihi + tarihi sokaklar",
        "istek": "Perşembe 09:30'da Fethiye Caddesi'nden çıkıp 17:00'de otele döneceğim. Tarihi konakları ve sokakları gezmek istiyorum. Öğlen vejetaryen yemek olsun.",
    },
    {
        "no": 5,
        "etiket": "Kebap tercihi + cami ve tarihi rota",
        "istek": "Cuma 09:30'da Kent Meydanı'ndan başlayıp 17:00'de Kent Meydanı'nda bitireceğim. Tarihi camileri ve yapıları görmek, öğlen kebap yemek istiyorum.",
    },
    {
        "no": 6,
        "etiket": "Yarım günlük sıkışık sabah programı (molasız)",
        "istek": "Salı 09:00'da İzmit Eski Gar'dayım, 12:00'de dönmem lazım. Yemek molası olmasın, en yakın tarihi yapıları göreyim.",
    },
    {
        "no": 7,
        "etiket": "Öğleden sonra kısa gezi",
        "istek": "Cumartesi 14:30'da İzmit Marina'dayım, 18:00'de oraya döneceğim. Sahil ve tarihi mekanları yürüyerek gezmek istiyorum.",
    },
    {
        "no": 8,
        "etiket": "2 günlük hafta sonu İzmit gezisi",
        "istek": "Hafta sonu 2 günlük İzmit gezisi planla. Fethiye Caddesi'nde konaklıyorum. Her gün 09:30-17:30 arası müze, tarihi yapı ve park görmek istiyorum.",
    },
    {
        "no": 9,
        "etiket": "3 günlük kapsamlı Kocaeli/İzmit keşfi",
        "istek": "Salı gününden başlayarak 3 gün İzmit'teyim. İzmit YHT Tren Garı yakınında kalıyorum. 09:30'dan 17:00'ye kadar müze, sahil, cami ve tarihi yapıları gezeyim.",
    },
    {
        "no": 10,
        "etiket": "Farklı başlangıç ve bitiş noktası",
        "istek": "Çarşamba 10:00'da SEKA Park Girişi'nden başlayıp 17:00'de Kent Meydanı'nda bitirmek istiyorum. Müze ve tarihi yerleri gezmek istiyorum.",
    },
    {
        "no": 11,
        "etiket": "Aile ve çocuk dostu bilim + park rotası",
        "istek": "Cumartesi 10:00'da İzmit YHT Tren Garı'ndan başlayıp 17:00'de döneceğim. Ailece bilim merkezi, müze ve park gezmek istiyoruz. Öğlen köfte yiyelim.",
    },
    {
        "no": 12,
        "etiket": "Müze hariç sadece açık hava + tarih",
        "istek": "Pazar 10:00'da İzmit Eski Gar'dan çıkıp 16:30'da döneceğim. Müze olmasın; park, sahil ve tarihi yapıları görmek istiyorum.",
    },
    {
        "no": 13,
        "etiket": "Ev yemekleri tercihi + 45 dk hızlı öğle molası",
        "istek": "Salı 09:30'da İzmit Eski Gar'dayım, 16:30'da döneceğim. 45 dk yemek molası ile ev yemekleri yemek, müze ve konakları gezmek istiyorum.",
    },
    {
        "no": 14,
        "etiket": "Özel öğle penceresi (12:30-13:30)",
        "istek": "Perşembe 09:30'da Kent Meydanı'ndan başlayıp 17:30'da döneceğim. 12:30-13:30 arası öğle yemeği molası olsun, tarihi yerleri gezeyim.",
    },
    {
        "no": 15,
        "etiket": "Seka Kağıt Müzesi hariç tutma testi",
        "istek": "Çarşamba 09:30'da İzmit Eski Gar'dayım, 17:00'de döneceğim. Seka Kağıt Müzesi'ni çıkar, diğer müzeleri ve tarihi yapıları gezmek istiyorum.",
    },
    {
        "no": 16,
        "etiket": "Pide/çorba tercihi + kısa yürüyüş",
        "istek": "Salı 10:30'da İzmit Eski Gar'dan çıkıp 16:00'da oraya döneceğim. Tarihi yapıları görmek ve öğlen pide yemek istiyorum.",
    },
    {
        "no": 17,
        "etiket": "Kafe/hafif mola + fotoğraf ve manzara",
        "istek": "Pazar 09:30'da İzmit Marina'dan başlayıp 16:30'da döneceğim. Manzara, fotoğraf ve tarihi konaklar ilgimi çekiyor. Öğlen kafe molası olsun.",
    },
    {
        "no": 18,
        "etiket": "Daha az müze, daha çok park tercihi",
        "istek": "Perşembe 09:30'da İzmit Eski Gar'dan başlayıp 17:30'da döneceğim. Daha az müze, daha çok park ve sahil görmek istiyorum.",
    },
    {
        "no": 19,
        "etiket": "Akşamüstü sahil ve yürüyüş yolu (müze kapanışı sonrası)",
        "istek": "Cuma 17:30'da Kent Meydanı'ndan başlayıp 20:00'de oraya döneceğim. Park, sahil ve camileri görmek istiyorum. Yemek molası olmasın.",
    },
    {
        "no": 20,
        "etiket": "Uzun 90 dk öğle molalı sakin tarih turu",
        "istek": "Cumartesi 10:00'da Fethiye Caddesi'nden başlayıp 17:30'da döneceğim. 90 dk yemek molası ile sakin bir tarihi yapı ve konak turu istiyorum.",
    },
]


def altin_seti_calistir() -> dict[str, Any]:
    """20 altın isteği çalıştırır ve toplu doğrulama tablosunu döndürür."""
    motor = rota_motoru_al()
    satirlar: list[dict[str, Any]] = []
    basarili = 0
    toplam_kapali_ihlali = 0
    toplam_uydurma_ihlali = 0

    for senaryo in ALTIN_ISTEK_SETI:
        sonuc = tam_plan_uret(senaryo["istek"], motor=motor, saglayici="yerel")
        rapor = plani_denetle(sonuc, motor=motor)
        hepsi_gecti = all(v["gecti"] for v in rapor.values())
        if hepsi_gecti:
            basarili += 1
        if not rapor["kapali_mekan"]["gecti"]:
            toplam_kapali_ihlali += 1
        if not rapor["uydurma_mekan"]["gecti"]:
            toplam_uydurma_ihlali += 1

        satirlar.append(
            {
                "no": senaryo["no"],
                "etiket": senaryo["etiket"],
                "gun_sayisi": sonuc["plan"]["gun_sayisi"],
                "durak_sayisi": sonuc["plan"]["toplam_durak"],
                "yurume_dk": sonuc["plan"]["toplam_yurume_dk"],
                "gecti": hepsi_gecti,
                "hatalar": [
                    f"{k}: {h}" for k, v in rapor.items() if not v["gecti"] for h in v["hatalar"]
                ],
            }
        )

    return {
        "toplam": len(ALTIN_ISTEK_SETI),
        "basarili": basarili,
        "kapali_mekan_ihlali": toplam_kapali_ihlali,
        "uydurma_mekan_ihlali": toplam_uydurma_ihlali,
        "satirlar": satirlar,
    }


@pytest.mark.parametrize("senaryo", ALTIN_ISTEK_SETI, ids=lambda s: f"istek_{s['no']:02d}")
def test_altin_istek(senaryo: dict[str, Any]) -> None:
    """Her bir altın istekte 0 kapalı mekan, 0 uydurma mekan ve tam kontrol başarısı."""
    sonuc = tam_plan_uret(senaryo["istek"], saglayici="yerel")
    rapor = plani_denetle(sonuc)
    basarisiz = {k: v["hatalar"] for k, v in rapor.items() if not v["gecti"]}
    assert not basarisiz, f"Senaryo #{senaryo['no']} ({senaryo['etiket']}) başarısız: {basarisiz}"
