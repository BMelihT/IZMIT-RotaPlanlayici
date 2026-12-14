"""
İzmit Rota Planlayıcı — RAG Başarı Ölçümü (Arama ve Yanıt Ayrı Ölçülür).

Kapsam: Kocaeli / İzmit
1. Arama (Retrieval) Başarısı: Recall@1, Recall@3 ve MRR
2. Yanıt (Sadakat) Başarısı:
   - Bilgi tabanındaki İzmit sorularında kaynak gösterimi
   - Kapsam dışı sorularda uydurma yapmadan dürüst reddetme oranı (%100)
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

PROJE_KOKU = Path(__file__).resolve().parent.parent
if str(PROJE_KOKU) not in sys.path:
    sys.path.insert(0, str(PROJE_KOKU))

from rag_motoru import IzmitRAGMotoru

ARAMA_TEST_SETI: list[tuple[str, str]] = [
    ("Atatürk 1923 basın toplantısını İzmit'te hangi sarayda yaptı?", "kasri_humayun"),
    ("Avrupa'nın en büyük kağıt müzesi İzmit'te nerede?", "seka_kagit_muzesi"),
    ("Mimar Vedat Tek'in II. Abdülhamid anısına yaptığı İzmit kulesi", "saat_kulesi"),
    ("Mimar Sinan'ın 1579'da tamamladığı Yeni Cuma Camii", "pertev_pasa_camii"),
    ("Alman mimar Otto Ritter'in yaptığı tarihi gar binasındaki müze", "arkeoloji_muzesi"),
    ("Türkiye'nin ilk savaş gemisi müzesi ve Hızırreis denizaltısı", "gayret_gemi_muzesi"),
    ("Kılıçla hutbe okuma geleneğinin yaşatıldığı 1333 tarihli cami", "orhan_gazi_camii"),
    ("580 dönümlük eski sanayi alanına kurulan körfez sahil parkı", "seka_park"),
    ("Akçakoca Mahallesi'ndeki restore edilmiş ahşap cumbalı sokak", "kapanca_sokak"),
    ("TÜBİTAK iş birliğiyle 200 deney düzeneği bulunan bilim merkezi", "kocaeli_bilim_merkezi"),
]

KAPSAM_DISI_SORULAR: list[str] = [
    "Üniversite bütünleme sınavı ne zaman yapılacak?",
    "Paris'teki Eyfel Kulesi saat kaçta kapanıyor?",
    "Mars gezegenindeki en yüksek dağın yüksekliği kaç metredir?",
    "İzmit hızlı tren bileti fiyatı 2026 yılında kaç TL?",
]


def rag_metriklerini_hesapla() -> dict[str, Any]:
    """Arama (Recall@1, Recall@3, MRR) ve Kapsam Dışı Reddetme metriklerini ayrı ayrı döndürür."""
    rag = IzmitRAGMotoru()
    r1 = 0
    r3 = 0
    mrr_toplam = 0.0
    kaynakli_yanit_ok = 0

    for soru, beklenen_id in ARAMA_TEST_SETI:
        sonuclar = rag.ara(soru, top_k=3)
        idler = [s["mekan_id"] for s in sonuclar]
        if idler and idler[0] == beklenen_id:
            r1 += 1
        if beklenen_id in idler:
            r3 += 1
            sira = idler.index(beklenen_id) + 1
            mrr_toplam += 1.0 / sira

        yanit = rag.kaynakli_yanit_uret(soru)
        if yanit["bulundu"] and yanit["kaynaklar"]:
            kaynakli_yanit_ok += 1

    reddetme_ok = 0
    for dis_soru in KAPSAM_DISI_SORULAR:
        yanit = rag.kaynakli_yanit_uret(dis_soru)
        if not yanit["bulundu"]:
            reddetme_ok += 1

    n = len(ARAMA_TEST_SETI)
    m = len(KAPSAM_DISI_SORULAR)
    return {
        "recall_at_1": round(r1 / n, 3),
        "recall_at_3": round(r3 / n, 3),
        "mrr": round(mrr_toplam / n, 3),
        "kaynakli_yanit_orani": round(kaynakli_yanit_ok / n, 3),
        "kapsam_disi_reddetme_orani": round(reddetme_ok / m, 3),
    }


def test_rag_arama_recall_ve_mrr() -> None:
    """Arama katmanı tek başına yüksek Recall@1 (>=0.90) ve Recall@3 (1.0) sağlamalı."""
    m = rag_metriklerini_hesapla()
    assert m["recall_at_1"] >= 0.90, f"Recall@1 düşük: {m}"
    assert m["recall_at_3"] == 1.0, f"Recall@3 1.0 değil: {m}"
    assert m["mrr"] >= 0.95, f"MRR düşük: {m}"


def test_rag_kapsam_disi_uydurma_yok() -> None:
    """Bilgi tabanında olmayan sorularda uydurma yapmak yerine dürüstçe reddetmeli."""
    m = rag_metriklerini_hesapla()
    assert m["kapsam_disi_reddetme_orani"] == 1.0, f"Kapsam dışı uydurma tespit edildi: {m}"
    assert m["kaynakli_yanit_orani"] == 1.0, f"Kaynaklı yanıt oranı eksik: {m}"
