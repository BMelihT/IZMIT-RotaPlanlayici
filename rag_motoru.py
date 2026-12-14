"""
Kocaeli (Gebze & Darıca) Rota Planlayıcı — Yerel RAG (Retrieval-Augmented Generation) Motoru.

Vikipedi ve Wikivoyage Gebze & Darıca metinlerini TF-IDF vektör uzayında indeksler,
mekan açıklamalarını kaynak göstererek getirir ve bilgi tabanında olmayan
sorular için uydurma yapmak yerine dürüstçe "bilgiye ulaşılamadı" döner.
"""

from __future__ import annotations

import json
import pickle
import re
from pathlib import Path
from typing import Any

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

PROJE_KOKU = Path(__file__).resolve().parent
BILGI_TABANI_YOLU = PROJE_KOKU / "veri" / "vektor_indeksi" / "izmit_bilgi_tabani.json"
INDEKS_YOLU = PROJE_KOKU / "veri" / "vektor_indeksi" / "tfidf_indeks.pkl"


def turkce_normallestir(metin: str) -> str:
    """Türkçe büyük/küçük harf (İ/i, I/ı) farklarını normalize eder."""
    if not metin:
        return ""
    ceviri = str.maketrans({"İ": "i", "I": "ı", "Ğ": "ğ", "Ü": "ü", "Ş": "ş", "Ö": "ö", "Ç": "ç"})
    temiz = metin.translate(ceviri).lower()
    temiz = re.sub(r"[^a-zçğıöşü0-9\s]", " ", temiz)
    return re.sub(r"\s+", " ", temiz).strip()


TURKCE_ETKISIZ_KELIMELER = {
    "ve", "veya", "ile", "bir", "bu", "şu", "o", "da", "de", "mi", "mı", "mu", "mü",
    "ne", "nasıl", "nerede", "hangi", "kaç", "zaman", "için", "olan", "olanlar",
    "izmit", "izmitte", "izmitin", "kocaeli", "kocaelide", "yılında", "tarihinde",
    "saat", "kaçta", "nedir", "hakkında", "bilgi", "yer", "mekan", "var", "yok",
}

KAPSAM_DISI_ANAHTARLAR = {
    "bütünleme", "sınav", "bilet", "fiyatı", "fiyat", "ücret", "ücreti", "tarife",
    "otobüs saati", "tramvay saati", "eyfel", "paris", "mars", "jüpiter", "hava durumu", "dolar",
}


class IzmitRAGMotoru:
    """İzmit mekanları için yerel TF-IDF tabanlı kaynaklı arama motoru."""

    def __init__(
        self,
        bilgi_tabani_yolu: Path = BILGI_TABANI_YOLU,
        indeks_yolu: Path = INDEKS_YOLU,
    ) -> None:
        self.bilgi_tabani_yolu = Path(bilgi_tabani_yolu)
        self.indeks_yolu = Path(indeks_yolu)
        self.belgeler: list[dict[str, Any]] = []
        self.kelime_vektorleyici: TfidfVectorizer | None = None
        self.karakter_vektorleyici: TfidfVectorizer | None = None
        self.kelime_matrisi = None
        self.karakter_matrisi = None
        self._yukle_veya_olustur()

    def _yukle_veya_olustur(self) -> None:
        with open(self.bilgi_tabani_yolu, "r", encoding="utf-8") as f:
            self.belgeler = json.load(f)

        belge_zamani = self.bilgi_tabani_yolu.stat().st_mtime
        if self.indeks_yolu.exists() and self.indeks_yolu.stat().st_mtime >= belge_zamani:
            try:
                with open(self.indeks_yolu, "rb") as f:
                    veri = pickle.load(f)
                self.kelime_vektorleyici = veri["kelime_vektorleyici"]
                self.karakter_vektorleyici = veri["karakter_vektorleyici"]
                self.kelime_matrisi = veri["kelime_matrisi"]
                self.karakter_matrisi = veri["karakter_matrisi"]
                return
            except Exception:
                pass

        self.indeksi_yeniden_olustur()

    def indeksi_yeniden_olustur(self) -> None:
        """Bilgi tabanından kelime + karakter n-gram TF-IDF indeksini üretip diske yazar."""
        korpus = [
            turkce_normallestir(f"{b['baslik']} {b['baslik']} {b['metin']} {b['kaynak']}")
            for b in self.belgeler
        ]
        self.kelime_vektorleyici = TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True)
        self.karakter_vektorleyici = TfidfVectorizer(
            analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True
        )
        self.kelime_matrisi = self.kelime_vektorleyici.fit_transform(korpus)
        self.karakter_matrisi = self.karakter_vektorleyici.fit_transform(korpus)

        self.indeks_yolu.parent.mkdir(parents=True, exist_ok=True)
        with open(self.indeks_yolu, "wb") as f:
            pickle.dump(
                {
                    "kelime_vektorleyici": self.kelime_vektorleyici,
                    "karakter_vektorleyici": self.karakter_vektorleyici,
                    "kelime_matrisi": self.kelime_matrisi,
                    "karakter_matrisi": self.karakter_matrisi,
                },
                f,
            )

    def ara(self, sorgu: str, top_k: int = 3, min_skor: float = 0.08) -> list[dict[str, Any]]:
        """Verilen sorgu için en alakalı Gebze & Darıca kaynak parçalarını skorlarıyla döndürür."""
        temiz_sorgu = turkce_normallestir(sorgu)
        if not temiz_sorgu or not self.belgeler:
            return []

        q_kelime = self.kelime_vektorleyici.transform([temiz_sorgu])
        q_karakter = self.karakter_vektorleyici.transform([temiz_sorgu])

        skor_kelime = cosine_similarity(q_kelime, self.kelime_matrisi)[0]
        skor_karakter = cosine_similarity(q_karakter, self.karakter_matrisi)[0]
        birlesik = 0.65 * skor_kelime + 0.35 * skor_karakter

        sirali_indeksler = np.argsort(birlesik)[::-1]
        sonuclar: list[dict[str, Any]] = []
        for idx in sirali_indeksler[:top_k]:
            skor = float(birlesik[idx])
            if skor < min_skor:
                continue
            belge = self.belgeler[int(idx)]
            sonuclar.append(
                {
                    "id": belge["id"],
                    "mekan_id": belge["mekan_id"],
                    "baslik": belge["baslik"],
                    "kaynak": belge["kaynak"],
                    "url": belge["url"],
                    "metin": belge["metin"],
                    "skor": round(skor, 4),
                }
            )
        return sonuclar

    def mekan_aciklamasi_getir(self, mekan_id: str, mekan_adi: str = "") -> dict[str, Any]:
        """Belirli bir mekan kimliği için doğrudan veya anlamsal kaynaklı açıklama döndürür."""
        for belge in self.belgeler:
            if belge["mekan_id"] == mekan_id:
                return {
                    "bulundu": True,
                    "mekan_id": mekan_id,
                    "baslik": belge["baslik"],
                    "aciklama": belge["metin"],
                    "kaynak": belge["kaynak"],
                    "url": belge["url"],
                    "skor": 1.0,
                }

        if mekan_adi:
            eslesmeler = self.ara(mekan_adi, top_k=1, min_skor=0.15)
            if eslesmeler:
                ilk = eslesmeler[0]
                return {
                    "bulundu": True,
                    "mekan_id": ilk["mekan_id"],
                    "baslik": ilk["baslik"],
                    "aciklama": ilk["metin"],
                    "kaynak": ilk["kaynak"],
                    "url": ilk["url"],
                    "skor": ilk["skor"],
                }

        return {
            "bulundu": False,
            "mekan_id": mekan_id,
            "baslik": mekan_adi or mekan_id,
            "aciklama": "Bu mekan için yerel Vikipedi/Wikivoyage özetine ulaşılamadı.",
            "kaynak": "Kayıtlı kaynak yok",
            "url": "",
            "skor": 0.0,
        }

    def kaynakli_yanit_uret(self, soru: str, top_k: int = 2, esik: float = 0.18) -> dict[str, Any]:
        """
        Yalnızca bilgi tabanındaki belgelerden kaynaklı yanıt oluşturur.
        Yeterli benzerlik yoksa veya soru kapsam dışındaysa (bilet fiyatı, sınav vb.)
        uydurma yapmadan bilgiye ulaşılamadığını belirtir.
        """
        temiz_soru = turkce_normallestir(soru)
        if any(k in temiz_soru for k in KAPSAM_DISI_ANAHTARLAR):
            return {
                "bulundu": False,
                "yanit": (
                    "Bu soru Gebze & Darıca yürüyüş rotası bilgi tabanının kapsamı dışındadır "
                    "(ör. bilet fiyatları, toplu taşıma tarifeleri veya bölge dışı konular). "
                    "Uydurma bilgi vermemek adına yanıt üretilmedi."
                ),
                "kaynaklar": [],
                "en_yuksek_skor": 0.0,
            }

        parcalar = self.ara(soru, top_k=top_k, min_skor=esik)
        sorgu_kelimeleri = {
            k for k in temiz_soru.split() if len(k) >= 3 and k not in TURKCE_ETKISIZ_KELIMELER
        }
        if parcalar and sorgu_kelimeleri:
            en_iyi_metin = turkce_normallestir(f"{parcalar[0]['baslik']} {parcalar[0]['metin']}")
            ortusme = sum(1 for k in sorgu_kelimeleri if k[:5] in en_iyi_metin)
            if ortusme == 0:
                parcalar = []

        if not parcalar:
            return {
                "bulundu": False,
                "yanit": (
                    "Bu soru hakkında Gebze & Darıca yerel bilgi tabanında doğrulanmış bir kaynağa "
                    "ulaşılamadı. Uydurma bilgi vermemek adına yanıt üretilmedi."
                ),
                "kaynaklar": [],
                "en_yuksek_skor": 0.0,
            }

        en_iyi = parcalar[0]
        satirlar = [f"{en_iyi['metin']} (Kaynak: {en_iyi['kaynak']})"]
        if len(parcalar) > 1 and parcalar[1]["skor"] >= en_iyi["skor"] * 0.72:
            satirlar.append(f"{parcalar[1]['metin']} (Kaynak: {parcalar[1]['kaynak']})")

        return {
            "bulundu": True,
            "yanit": " ".join(satirlar),
            "kaynaklar": [
                {"baslik": p["baslik"], "kaynak": p["kaynak"], "url": p["url"], "skor": p["skor"]}
                for p in parcalar
            ],
            "en_yuksek_skor": en_iyi["skor"],
        }


_TEKIL_RAG: IzmitRAGMotoru | None = None


def rag_motoru_al() -> IzmitRAGMotoru:
    """Uygulama genelinde paylaşılan tekil RAG motoru örneğini döndürür."""
    global _TEKIL_RAG
    if _TEKIL_RAG is None:
        _TEKIL_RAG = IzmitRAGMotoru()
    return _TEKIL_RAG
