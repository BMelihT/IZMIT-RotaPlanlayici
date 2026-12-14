"""
Kocaeli (Gebze & Darıca) Rota Planlayıcı — Deterministik Rota Optimizasyon ve Zaman Çizelgesi Motoru.

Temel İlkeler:
- Sıralama, yürüme süreleri, mesafeler, açılış saati denetimi, öğle molası yerleştirme
  ve saat çizelgesi YALNIZ bu modülde kod ile hesaplanır; dil modeline bırakılmaz.
- Hiçbir kapalı mekan veya katalog dışı (uydurma) mekan plana alınmaz.
- Açılış saati kayıtlı olmayan yerler için saat uydurulmaz; "açılış saati bilinmiyor" uyarısı verilir.
- Ücretli harici servis gerektirmez; yerel Gebze-Darıca yaya matrisi ve isteğe bağlı açık kaynak OSRM kullanır.
"""

from __future__ import annotations

import json
import math
import os
from itertools import permutations
from pathlib import Path
from typing import Any

import requests

PROJE_KOKU = Path(__file__).resolve().parent
MEKANLAR_YOLU = PROJE_KOKU / "veri" / "mekanlar.json"
KATEGORI_SURELERI_YOLU = PROJE_KOKU / "veri" / "kategori_sureleri.json"
ROTA_ONBELLEK_YOLU = PROJE_KOKU / "veri" / "rota_onbellek.json"

GUNLER = [
    "pazartesi",
    "sali",
    "carsamba",
    "persembe",
    "cuma",
    "cumartesi",
    "pazar",
]

GUN_ETIKETLERI = {
    "pazartesi": "Pazartesi",
    "sali": "Salı",
    "carsamba": "Çarşamba",
    "persembe": "Perşembe",
    "cuma": "Cuma",
    "cumartesi": "Cumartesi",
    "pazar": "Pazar",
}

# Ortalama şehir içi yaya yürüyüş hızı: 4.5 km/saat = 75 m/dk
YURUME_HIZI_M_DK = 75.0
SOKAK_KIVRIM_KATSAYISI = 1.28


def saat_to_dk(saat_str: str) -> int:
    """'09:30' veya '09.30' biçimindeki saati gün içi dakikaya çevirir."""
    parcalar = saat_str.strip().replace(".", ":").split(":")
    saat = int(parcalar[0])
    dakika = int(parcalar[1]) if len(parcalar) > 1 else 0
    return saat * 60 + dakika


def dk_to_saat(toplam_dk: int) -> str:
    """Gün içi dakikayı 'HH:MM' biçimine çevirir."""
    toplam_dk = max(0, int(round(toplam_dk)))
    saat = (toplam_dk // 60) % 24
    dakika = toplam_dk % 60
    return f"{saat:02d}:{dakika:02d}"


def haversine_metre(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """İki WGS84 koordinatı arasındaki kuş uçuşu mesafeyi metre cinsinden hesaplar."""
    r = 6371000.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = (
        math.sin(dphi / 2) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    )
    return 2 * r * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def _norm(metin: str) -> str:
    ceviri = str.maketrans({"İ": "i", "I": "ı", "Ğ": "ğ", "Ü": "ü", "Ş": "ş", "Ö": "ö", "Ç": "ç"})
    return metin.translate(ceviri).lower().strip()


class IzmitRotaMotoru:
    """Kocaeli / İzmit için deterministik yürüyüş rotası optimizasyon motoru."""

    def __init__(
        self,
        mekanlar_yolu: Path = MEKANLAR_YOLU,
        kategori_yolu: Path = KATEGORI_SURELERI_YOLU,
        canli_api_kullan: bool = False,
    ) -> None:
        self.mekanlar_yolu = Path(mekanlar_yolu)
        self.kategori_yolu = Path(kategori_yolu)
        self.canli_api_kullan = canli_api_kullan

        with open(self.mekanlar_yolu, "r", encoding="utf-8") as f:
            self.veri: dict[str, Any] = json.load(f)
        with open(self.kategori_yolu, "r", encoding="utf-8") as f:
            self.kategori_sureleri: dict[str, Any] = json.load(f)

        self.baslangic_noktalari: dict[str, dict[str, Any]] = {
            n["id"]: n for n in self.veri["baslangic_noktalari"]
        }
        self.gezilecek_yerler: dict[str, dict[str, Any]] = {
            m["id"]: m for m in self.veri["gezilecek_yerler"]
        }
        self.yemek_yerleri: dict[str, dict[str, Any]] = {
            y["id"]: y for y in self.veri["yemek_yerleri"]
        }
        self.tum_noktalar: dict[str, dict[str, Any]] = {}
        self.tum_noktalar.update(self.baslangic_noktalari)
        self.tum_noktalar.update(self.gezilecek_yerler)
        self.tum_noktalar.update(self.yemek_yerleri)

        self.gercek_matris: dict[str, dict[str, int]] = self.veri.get(
            "gercek_yurume_matrisi_dk", {}
        )
        self._rota_onbellek: dict[str, dict[str, Any]] = self._onbellek_yukle()

    def _onbellek_yukle(self) -> dict[str, dict[str, Any]]:
        if ROTA_ONBELLEK_YOLU.exists():
            try:
                with open(ROTA_ONBELLEK_YOLU, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                return {}
        return {}

    def _onbellek_kaydet(self) -> None:
        try:
            ROTA_ONBELLEK_YOLU.parent.mkdir(parents=True, exist_ok=True)
            with open(ROTA_ONBELLEK_YOLU, "w", encoding="utf-8") as f:
                json.dump(self._rota_onbellek, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Nokta çözümleme ve yürüme süresi / mesafesi hesaplama
    # ------------------------------------------------------------------
    def baslangic_noktasi_coz(self, ifade: str | None) -> str:
        """Kullanıcının yazdığı başlangıç/bitiş adını geçerli İzmit noktasına eşler."""
        if not ifade:
            return "eski_gar"
        temiz = _norm(ifade)
        if ifade in self.tum_noktalar:
            return ifade
        for nid, nokta in self.baslangic_noktalari.items():
            if temiz == _norm(nokta["ad"]) or temiz == _norm(nokta["kisa_ad"]):
                return nid
            for es in nokta.get("es_anlamlilar", []):
                if es in temiz or temiz in es:
                    return nid
        for mid, mekan in self.gezilecek_yerler.items():
            if temiz in _norm(mekan["ad"]) or _norm(mekan["ad"]) in temiz:
                return mid
            if temiz in _norm(mekan.get("tam_ad", "")):
                return mid
        return "eski_gar"

    def yurume_bilgisi(self, kaynak_id: str, hedef_id: str) -> tuple[int, int]:
        """
        İki nokta arasındaki (yürüme_süresi_dk, mesafe_metre) çiftini döndürür.
        1) Önce Gebze & Darıca gerçek yaya matrisi kontrol edilir.
        2) Sonra yerel disk önbelleği kontrol edilir.
        3) İsteğe bağlı açık kaynak OSRM çağrısı yapılır ve önbelleklenir.
        4) Çevrimdışı durumda sokak kıvrım katsayılı deterministik yaya hesabı kullanılır.
        """
        if kaynak_id == hedef_id:
            return 0, 0

        if kaynak_id in self.gercek_matris and hedef_id in self.gercek_matris[kaynak_id]:
            dk = int(self.gercek_matris[kaynak_id][hedef_id])
            metre = max(120, int(round(dk * YURUME_HIZI_M_DK)))
            return dk, metre
        if hedef_id in self.gercek_matris and kaynak_id in self.gercek_matris[hedef_id]:
            dk = int(self.gercek_matris[hedef_id][kaynak_id])
            metre = max(120, int(round(dk * YURUME_HIZI_M_DK)))
            return dk, metre

        anahtar = f"{kaynak_id}->{hedef_id}"
        if anahtar in self._rota_onbellek:
            kayit = self._rota_onbellek[anahtar]
            return int(kayit["dk"]), int(kayit["metre"])

        n1 = self.tum_noktalar[kaynak_id]
        n2 = self.tum_noktalar[hedef_id]

        if self.canli_api_kullan:
            canli = self._canli_yaya_rotasi_sorgula(n1, n2)
            if canli is not None:
                dk, metre = canli
                self._rota_onbellek[anahtar] = {"dk": dk, "metre": metre}
                self._onbellek_kaydet()
                return dk, metre

        kus_ucusu = haversine_metre(n1["lat"], n1["lon"], n2["lat"], n2["lon"])
        yaya_metre = max(80, int(round(kus_ucusu * SOKAK_KIVRIM_KATSAYISI)))
        yaya_dk = max(2, int(round(yaya_metre / YURUME_HIZI_M_DK)))
        return yaya_dk, yaya_metre

    def _canli_yaya_rotasi_sorgula(
        self, n1: dict[str, Any], n2: dict[str, Any]
    ) -> tuple[int, int] | None:
        osrm_url = os.getenv("OSRM_BASE_URL", "https://router.project-osrm.org").strip().rstrip("/")
        if not osrm_url.startswith(("https://", "http://")):
            return None
        try:
            url = (
                f"{osrm_url}/route/v1/foot/"
                f"{n1['lon']},{n1['lat']};{n2['lon']},{n2['lat']}?overview=false"
            )
            r = requests.get(url, timeout=4)
            if r.ok:
                rota = r.json()["routes"][0]
                return max(1, int(round(rota["duration"] / 60))), int(round(rota["distance"]))
        except Exception:
            pass
        return None

    # ------------------------------------------------------------------
    # Kalış süresi ve açılış saati denetimi
    # ------------------------------------------------------------------
    def kalis_suresi_getir(
        self, mekan: dict[str, Any], ozel_kategori_sureleri: dict[str, int] | None = None
    ) -> int:
        kategori = mekan["kategori"]
        if ozel_kategori_sureleri and kategori in ozel_kategori_sureleri:
            return int(ozel_kategori_sureleri[kategori])
        return int(self.kategori_sureleri.get(kategori, {}).get("varsayilan_dk", 30))

    def mekan_acilis_durumu(
        self, mekan: dict[str, Any], gun: str
    ) -> tuple[str, int | None, int | None]:
        """
        Dönüş: (durum, acilis_dk, kapanis_dk)
        durum: 'acik' | 'kapali' | 'bilinmiyor'
        """
        acilis = mekan.get("acilis_saati")
        if acilis is None:
            return "bilinmiyor", None, None
        gun_araligi = acilis.get(gun)
        if gun_araligi is None:
            return "kapali", None, None
        return "acik", saat_to_dk(gun_araligi[0]), saat_to_dk(gun_araligi[1])

    def mekan_zamaninda_acik_mi(
        self, mekan: dict[str, Any], gun: str, varis_dk: int, kalis_dk: int
    ) -> tuple[bool, int, str]:
        """Belirtilen varış ve kalış süresinde mekanın açık olup olmadığını doğrular."""
        durum, acilis_dk, kapanis_dk = self.mekan_acilis_durumu(mekan, gun)
        if durum == "bilinmiyor":
            return True, varis_dk, "bilinmiyor"
        if durum == "kapali":
            return False, varis_dk, "kapali"

        assert acilis_dk is not None and kapanis_dk is not None
        etkin_varis = varis_dk
        if etkin_varis < acilis_dk:
            if acilis_dk - etkin_varis <= 25:
                etkin_varis = acilis_dk
            else:
                return False, varis_dk, "kapali"

        if etkin_varis + kalis_dk > kapanis_dk:
            return False, etkin_varis, "kapali"
        return True, etkin_varis, "acik"

    # ------------------------------------------------------------------
    # Mekan filtreleme ve yemek yeri önerisi
    # ------------------------------------------------------------------
    def ilgi_alanina_gore_mekanlar(
        self,
        ilgi_alanlari: list[str] | None = None,
        haric_tutulanlar: set[str] | None = None,
        tercih_agirliklari: dict[str, float] | None = None,
        referans_baslangic_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """Katalogdaki Gebze & Darıca mekanlarını ilgi alanları ve yakınlığa göre puanlayıp sıralar."""
        haric = haric_tutulanlar or set()
        ilgiler = [_norm(i) for i in (ilgi_alanlari or []) if i.strip()]
        agirlik = tercih_agirliklari or {}

        es_anlam = {
            "müze": ["müze", "arkeoloji", "sanat", "kültür"],
            "tarihi yapı": ["tarihi yapı", "konak", "anıt", "cami", "mimari", "arkeoloji"],
            "tarih": ["tarihi yapı", "konak", "anıt", "müze", "arkeoloji", "cami"],
            "park": ["park", "sahil", "doğa", "yürüyüş", "manzara", "aile"],
            "sahil": ["sahil", "park", "manzara", "yürüyüş"],
            "doğa": ["park", "sahil", "doğa", "yürüyüş", "aile"],
            "cami": ["cami", "tarihi yapı", "mimari"],
            "konak": ["konak", "tarihi yapı", "müze"],
            "kültür": ["kültür", "müze", "tarihi yapı", "sanat"],
            "aile": ["aile", "park", "sahil", "doğa", "bilim"],
            "manzara": ["manzara", "sahil", "park", "fotoğraf", "anıt"],
        }

        hedef_etiketler: set[str] = set()
        for ilgi in ilgiler:
            hedef_etiketler.add(ilgi)
            for anahtar, degerler in es_anlam.items():
                if anahtar in ilgi or ilgi in anahtar:
                    hedef_etiketler.update(degerler)

        ref_id = (
            self.baslangic_noktasi_coz(referans_baslangic_id)
            if referans_baslangic_id
            else None
        )

        puanli: list[tuple[float, dict[str, Any]]] = []
        for mid, mekan in self.gezilecek_yerler.items():
            if mid in haric:
                continue
            etiketler = {_norm(e) for e in mekan.get("ilgi_alanlari", [])}
            etiketler.add(_norm(mekan["kategori"]))

            if not hedef_etiketler:
                eslesme_puani = 1.0
            else:
                kesisim = etiketler.intersection(hedef_etiketler)
                if not kesisim:
                    continue
                eslesme_puani = len(kesisim) * 2.5

            kat_carpan = float(agirlik.get(mekan["kategori"], 1.0))
            if kat_carpan <= 0:
                continue

            yakinlik_bonusu = 0.0
            if ref_id and ref_id in self.tum_noktalar:
                yurume_dk, _ = self.yurume_bilgisi(ref_id, mid)
                # Yürüyerek erişilebilir alt bölgeyi (ör. Gebze Merkez, Eskihisar veya Darıca Sahil) öne çıkar
                yakinlik_bonusu = max(0.0, (45.0 - min(45.0, float(yurume_dk))) / 15.0)

            toplam_puan = (
                eslesme_puani + mekan.get("oncelik", 5) * 0.4 + yakinlik_bonusu
            ) * kat_carpan
            puanli.append((toplam_puan, mekan))

        if not puanli:
            for mid, mekan in self.gezilecek_yerler.items():
                if mid not in haric:
                    puanli.append((float(mekan.get("oncelik", 5)), mekan))

        puanli.sort(key=lambda x: (-x[0], x[1]["id"]))
        return [m for _, m in puanli]

    def yemek_yeri_oner(
        self,
        referans_nokta_id: str,
        yemek_tercihi: str | None = None,
        ogle_saati_dk: int = 12 * 60 + 30,
        maks_yurume_dk: int = 10,
        adet: int = 3,
    ) -> list[dict[str, Any]]:
        """
        Referans duraktan EN ÇOK `maks_yurume_dk` (varsayılan 10 dk) yürüme mesafesindeki
        katalog restoranlarından 2-3 uygun seçenek döndürür.
        Listede olmayan hiçbir yer önerilmez.
        """
        tercih_norm = _norm(yemek_tercihi or "")
        adaylar: list[tuple[float, dict[str, Any]]] = []

        for yid, restoran in self.yemek_yerleri.items():
            dk, metre = self.yurume_bilgisi(referans_nokta_id, yid)
            if dk > maks_yurume_dk:
                continue

            acilis = restoran.get("acilis_saati")
            acilis_durumu = "bilinmiyor"
            acilis_metni = "Açılış saati bilinmiyor"
            if acilis:
                ac_dk, kap_dk = saat_to_dk(acilis[0]), saat_to_dk(acilis[1])
                if not (ac_dk <= ogle_saati_dk <= kap_dk - 30):
                    continue
                acilis_durumu = "acik"
                acilis_metni = f"{acilis[0]}-{acilis[1]}"

            mutfaklar = [_norm(m) for m in restoran.get("mutfak", [])]
            tercih_uyumu = 0.0
            if tercih_norm:
                for m in mutfaklar:
                    if tercih_norm in m or m in tercih_norm:
                        tercih_uyumu = 10.0
                        break
                if tercih_uyumu == 0.0:
                    for kelime in tercih_norm.split():
                        if len(kelime) >= 3 and any(kelime in m for m in mutfaklar):
                            tercih_uyumu = 6.0
                            break

            skor = tercih_uyumu * 10.0 - dk * 1.2 + (1.0 if acilis_durumu == "acik" else 0.0)
            adaylar.append(
                (
                    skor,
                    {
                        "id": yid,
                        "ad": restoran["ad"],
                        "mutfak": restoran["mutfak"],
                        "adres": restoran["adres"],
                        "lat": restoran["lat"],
                        "lon": restoran["lon"],
                        "yurume_dk": dk,
                        "mesafe_m": metre,
                        "fiyat_araligi": restoran.get("fiyat_araligi", "Bilinmiyor"),
                        "acilis_durumu": acilis_durumu,
                        "acilis_metni": acilis_metni,
                        "aciklama": restoran.get("aciklama", ""),
                        "tercih_uyumlu": tercih_uyumu > 0,
                    },
                )
            )

        adaylar.sort(key=lambda x: (-x[0], x[1]["yurume_dk"], x[1]["id"]))
        return [item for _, item in adaylar[:adet]]

    # ------------------------------------------------------------------
    # En kısa yürüyüş sırası optimizasyonu (Exact TSP: Permütasyon / Held-Karp DP)
    # ------------------------------------------------------------------
    def en_kisa_sirayi_bul(
        self, baslangic_id: str, durak_idleri: list[str], bitis_id: str
    ) -> tuple[list[str], int]:
        """
        `baslangic_id` -> (durak_idleri permütasyonu) -> `bitis_id` için
        toplam yürüme süresini minimize eden kesin en kısa sırayı döndürür.
        """
        n = len(durak_idleri)
        if n == 0:
            dk, _ = self.yurume_bilgisi(baslangic_id, bitis_id)
            return [], dk
        if n == 1:
            d1, _ = self.yurume_bilgisi(baslangic_id, durak_idleri[0])
            d2, _ = self.yurume_bilgisi(durak_idleri[0], bitis_id)
            return list(durak_idleri), d1 + d2

        if n <= 7:
            en_iyi_sira: list[str] = list(durak_idleri)
            en_az_dk = 10**9
            for perm in permutations(durak_idleri):
                toplam = self.yurume_bilgisi(baslangic_id, perm[0])[0]
                for i in range(n - 1):
                    toplam += self.yurume_bilgisi(perm[i], perm[i + 1])[0]
                toplam += self.yurume_bilgisi(perm[-1], bitis_id)[0]
                if toplam < en_az_dk:
                    en_az_dk = toplam
                    en_iyi_sira = list(perm)
            return en_iyi_sira, en_az_dk

        if n <= 12:
            m_mat = [
                [self.yurume_bilgisi(durak_idleri[i], durak_idleri[j])[0] for j in range(n)]
                for i in range(n)
            ]
            bas_vec = [self.yurume_bilgisi(baslangic_id, durak_idleri[i])[0] for i in range(n)]
            bit_vec = [self.yurume_bilgisi(durak_idleri[i], bitis_id)[0] for i in range(n)]

            dp: dict[tuple[int, int], tuple[int, int]] = {}
            for i in range(n):
                dp[(1 << i, i)] = (bas_vec[i], -1)

            for mask in range(1, 1 << n):
                for last in range(n):
                    if not (mask & (1 << last)):
                        continue
                    mevcut = dp.get((mask, last))
                    if mevcut is None:
                        continue
                    maliyet = mevcut[0]
                    for nxt in range(n):
                        if mask & (1 << nxt):
                            continue
                        nmask = mask | (1 << nxt)
                        yeni_maliyet = maliyet + m_mat[last][nxt]
                        eski = dp.get((nmask, nxt))
                        if eski is None or yeni_maliyet < eski[0]:
                            dp[(nmask, nxt)] = (yeni_maliyet, last)

            tam_mask = (1 << n) - 1
            en_iyi_son = -1
            en_az_dk = 10**9
            for last in range(n):
                maliyet, _ = dp[(tam_mask, last)]
                toplam = maliyet + bit_vec[last]
                if toplam < en_az_dk:
                    en_az_dk = toplam
                    en_iyi_son = last

            sira_idx: list[int] = []
            mask = tam_mask
            cur = en_iyi_son
            while cur != -1:
                sira_idx.append(cur)
                _, prev = dp[(mask, cur)]
                mask ^= 1 << cur
                cur = prev
            sira_idx.reverse()
            return [durak_idleri[i] for i in sira_idx], en_az_dk

        kalan = set(durak_idleri)
        sira: list[str] = []
        mevcut_id = baslangic_id
        while kalan:
            en_yakin = min(kalan, key=lambda x: self.yurume_bilgisi(mevcut_id, x)[0])
            sira.append(en_yakin)
            kalan.remove(en_yakin)
            mevcut_id = en_yakin

        def yol_maliyeti(seq: list[str]) -> int:
            t = self.yurume_bilgisi(baslangic_id, seq[0])[0]
            for i in range(len(seq) - 1):
                t += self.yurume_bilgisi(seq[i], seq[i + 1])[0]
            t += self.yurume_bilgisi(seq[-1], bitis_id)[0]
            return t

        iyilesti = True
        while iyilesti:
            iyilesti = False
            mevcut_m = yol_maliyeti(sira)
            for i in range(n - 1):
                for j in range(i + 1, n):
                    aday = sira[:i] + list(reversed(sira[i : j + 1])) + sira[j + 1 :]
                    m = yol_maliyeti(aday)
                    if m < mevcut_m:
                        sira = aday
                        mevcut_m = m
                        iyilesti = True
        return sira, yol_maliyeti(sira)

    # ------------------------------------------------------------------
    # Tek günlük zaman çizelgesi inşası (açılış saati + öğle molası + dönüş)
    # ------------------------------------------------------------------
    def _cizelge_kur(
        self,
        baslangic_id: str,
        bitis_id: str,
        sirali_duraklar: list[str],
        baslangic_dk: int,
        bitis_dk: int,
        gun: str,
        ogle_molasi_istiyor: bool,
        ogle_suresi_dk: int,
        ogle_baslangic_dk: int,
        ogle_bitis_dk: int,
        yemek_tercihi: str | None,
        ozel_kategori_sureleri: dict[str, int] | None,
    ) -> dict[str, Any]:
        """Verilen sıralı durak listesi için saat saat tam çizelgeyi kurar."""

        def _simulasyon(ogle_ekleme_indeksi: int | None) -> dict[str, Any] | None:
            adimlar: list[dict[str, Any]] = []
            mevcut_id = baslangic_id
            mevcut_dk = baslangic_dk
            toplam_yurume_dk = 0
            toplam_mesafe_m = 0
            ogle_eklendi = False
            uyarilar: list[str] = []

            bas_nokta = self.tum_noktalar[baslangic_id]
            adimlar.append(
                {
                    "tip": "baslangic",
                    "id": baslangic_id,
                    "ad": bas_nokta.get("ad", baslangic_id),
                    "kategori": "başlangıç",
                    "varis": dk_to_saat(baslangic_dk),
                    "ayrilis": dk_to_saat(baslangic_dk),
                    "varis_dk": baslangic_dk,
                    "ayrilis_dk": baslangic_dk,
                    "kalis_dk": 0,
                    "onceki_yurume_dk": 0,
                    "onceki_mesafe_m": 0,
                    "lat": bas_nokta["lat"],
                    "lon": bas_nokta["lon"],
                    "acilis_durumu": "acik",
                    "acilis_notu": "Başlangıç noktası",
                    "tamamlandi": False,
                }
            )

            def _ogle_ekle(ref_id: str) -> bool:
                nonlocal mevcut_id, mevcut_dk, toplam_yurume_dk, toplam_mesafe_m, ogle_eklendi
                oneriler = self.yemek_yeri_oner(
                    referans_nokta_id=ref_id,
                    yemek_tercihi=yemek_tercihi,
                    ogle_saati_dk=max(mevcut_dk, ogle_baslangic_dk),
                    maks_yurume_dk=10,
                    adet=3,
                )
                if not oneriler:
                    return False

                birincil = oneriler[0]
                yurume_dk = birincil["yurume_dk"]
                mesafe_m = birincil["mesafe_m"]
                varis = mevcut_dk + yurume_dk

                if varis < ogle_baslangic_dk:
                    if ogle_baslangic_dk - varis <= 25:
                        varis = ogle_baslangic_dk
                    else:
                        return False

                if varis > ogle_bitis_dk:
                    return False

                ayrilis = varis + ogle_suresi_dk
                toplam_yurume_dk += yurume_dk
                toplam_mesafe_m += mesafe_m
                mevcut_dk = ayrilis
                mevcut_id = birincil["id"]
                ogle_eklendi = True

                for o in oneriler:
                    if o["acilis_durumu"] == "bilinmiyor":
                        uyarilar.append(
                            f"{o['ad']} için açılış saati bilinmiyor; gitmeden önce teyit ediniz."
                        )

                adimlar.append(
                    {
                        "tip": "ogle_yemegi",
                        "id": birincil["id"],
                        "ad": "Öğle Yemeği",
                        "secili_restoran": birincil["ad"],
                        "kategori": "öğle_yemeği",
                        "varis": dk_to_saat(varis),
                        "ayrilis": dk_to_saat(ayrilis),
                        "varis_dk": varis,
                        "ayrilis_dk": ayrilis,
                        "kalis_dk": ogle_suresi_dk,
                        "onceki_yurume_dk": yurume_dk,
                        "onceki_mesafe_m": mesafe_m,
                        "referans_durak_id": ref_id,
                        "lat": birincil["lat"],
                        "lon": birincil["lon"],
                        "restoran_onerileri": oneriler,
                        "acilis_durumu": birincil["acilis_durumu"],
                        "acilis_notu": birincil["acilis_metni"],
                        "tamamlandi": False,
                    }
                )
                return True

            if ogle_ekleme_indeksi == 0 and ogle_molasi_istiyor:
                if not _ogle_ekle(mevcut_id):
                    return None

            for idx, mid in enumerate(sirali_duraklar):
                mekan = self.gezilecek_yerler[mid]
                yurume_dk, mesafe_m = self.yurume_bilgisi(mevcut_id, mid)
                ham_varis = mevcut_dk + yurume_dk
                kalis_dk = self.kalis_suresi_getir(mekan, ozel_kategori_sureleri)

                uygun, etkin_varis, durum = self.mekan_zamaninda_acik_mi(
                    mekan, gun, ham_varis, kalis_dk
                )
                if not uygun:
                    return None

                ayrilis = etkin_varis + kalis_dk
                toplam_yurume_dk += yurume_dk
                toplam_mesafe_m += mesafe_m
                mevcut_dk = ayrilis
                mevcut_id = mid

                if durum == "bilinmiyor":
                    uyarilar.append(
                        f"{mekan['ad']} için açılış saati bilinmiyor; gitmeden önce kontrol ediniz."
                    )

                adimlar.append(
                    {
                        "tip": "durak",
                        "id": mid,
                        "ad": mekan["ad"],
                        "tam_ad": mekan.get("tam_ad", mekan["ad"]),
                        "kategori": mekan["kategori"],
                        "varis": dk_to_saat(etkin_varis),
                        "ayrilis": dk_to_saat(ayrilis),
                        "varis_dk": etkin_varis,
                        "ayrilis_dk": ayrilis,
                        "kalis_dk": kalis_dk,
                        "onceki_yurume_dk": yurume_dk,
                        "onceki_mesafe_m": mesafe_m,
                        "lat": mekan["lat"],
                        "lon": mekan["lon"],
                        "adres": mekan.get("adres", ""),
                        "acilis_durumu": durum,
                        "acilis_notu": (
                            "Açılış saati bilinmiyor"
                            if durum == "bilinmiyor"
                            else mekan.get("acilis_notu", "")
                        ),
                        "kisa_ozet": mekan.get("kisa_ozet", ""),
                        "tamamlandi": False,
                    }
                )

                if ogle_ekleme_indeksi == idx + 1 and ogle_molasi_istiyor:
                    if not _ogle_ekle(mid):
                        return None

            donus_yurume_dk, donus_mesafe_m = self.yurume_bilgisi(mevcut_id, bitis_id)
            donus_dk = mevcut_dk + donus_yurume_dk
            if donus_dk > bitis_dk:
                return None

            toplam_yurume_dk += donus_yurume_dk
            toplam_mesafe_m += donus_mesafe_m

            bit_nokta = self.tum_noktalar[bitis_id]
            adimlar.append(
                {
                    "tip": "bitis",
                    "id": bitis_id,
                    "ad": bit_nokta.get("ad", bitis_id),
                    "kategori": "dönüş",
                    "varis": dk_to_saat(donus_dk),
                    "ayrilis": dk_to_saat(donus_dk),
                    "varis_dk": donus_dk,
                    "ayrilis_dk": donus_dk,
                    "kalis_dk": 0,
                    "onceki_yurume_dk": donus_yurume_dk,
                    "onceki_mesafe_m": donus_mesafe_m,
                    "lat": bit_nokta["lat"],
                    "lon": bit_nokta["lon"],
                    "acilis_durumu": "acik",
                    "acilis_notu": "Dönüş / Bitiş noktası",
                    "tamamlandi": False,
                }
            )

            if ogle_molasi_istiyor and not ogle_eklendi:
                return None

            return {
                "gecerli": True,
                "adimlar": adimlar,
                "toplam_yurume_dk": toplam_yurume_dk,
                "toplam_mesafe_m": toplam_mesafe_m,
                "toplam_mesafe_km": round(toplam_mesafe_m / 1000.0, 2),
                "donus_saati": dk_to_saat(donus_dk),
                "donus_dk": donus_dk,
                "ogle_eklendi": ogle_eklendi,
                "uyarilar": list(dict.fromkeys(uyarilar)),
            }

        if ogle_molasi_istiyor:
            en_iyi: dict[str, Any] | None = None
            for slot in range(len(sirali_duraklar) + 1):
                sonuc = _simulasyon(slot)
                if sonuc is not None:
                    if en_iyi is None or sonuc["toplam_yurume_dk"] < en_iyi["toplam_yurume_dk"]:
                        en_iyi = sonuc
            if en_iyi is not None:
                return en_iyi
            return {"gecerli": False}

        sonuc = _simulasyon(None)
        return sonuc if sonuc is not None else {"gecerli": False}

    # ------------------------------------------------------------------
    # Ana planlayıcı (tek gün ve çok gün)
    # ------------------------------------------------------------------
    def tek_gun_planla(
        self,
        baslangic_id: str,
        bitis_id: str,
        baslangic_saati: str,
        bitis_saati: str,
        aday_mekanlar: list[dict[str, Any]],
        gun: str = "carsamba",
        ogle_molasi_istiyor: bool = True,
        ogle_suresi_dk: int = 60,
        ogle_pencere_baslangic: str = "12:00",
        ogle_pencere_bitis: str = "14:15",
        yemek_tercihi: str | None = None,
        ozel_kategori_sureleri: dict[str, int] | None = None,
        maks_durak: int = 6,
    ) -> dict[str, Any]:
        """Tek bir gün için açılış saatlerine ve zaman penceresine tam uyan en kısa yürüyüş planını üretir."""
        bas_dk = saat_to_dk(baslangic_saati)
        bit_dk = saat_to_dk(bitis_saati)
        ogle_bas_dk = saat_to_dk(ogle_pencere_baslangic)
        ogle_bit_dk = saat_to_dk(ogle_pencere_bitis)

        uyarilar: list[str] = []
        kapali_elenenler: list[dict[str, Any]] = []
        sigmayan_yerler: list[dict[str, Any]] = []

        uygun_adaylar: list[dict[str, Any]] = []
        for mekan in aday_mekanlar:
            durum, ac_dk, kap_dk = self.mekan_acilis_durumu(mekan, gun)
            if durum == "kapali":
                kapali_elenenler.append(
                    {
                        "id": mekan["id"],
                        "ad": mekan["ad"],
                        "neden": f"{GUN_ETIKETLERI.get(gun, gun)} günü kapalı.",
                    }
                )
                uyarilar.append(
                    f"{mekan['ad']} {GUN_ETIKETLERI.get(gun, gun)} günü kapalı olduğu için plana eklenmedi."
                )
                continue
            if durum == "acik" and ac_dk is not None and kap_dk is not None:
                kalis = self.kalis_suresi_getir(mekan, ozel_kategori_sureleri)
                if bas_dk + kalis > kap_dk or bit_dk < ac_dk + kalis:
                    kapali_elenenler.append(
                        {
                            "id": mekan["id"],
                            "ad": mekan["ad"],
                            "neden": "Seçilen saat aralığı mekanın çalışma saatleriyle örtüşmüyor.",
                        }
                    )
                    uyarilar.append(
                        f"{mekan['ad']} seçilen saat aralığında açık olmadığı için plana eklenmedi."
                    )
                    continue
            uygun_adaylar.append(mekan)

        etkin_ogle = ogle_molasi_istiyor
        if etkin_ogle:
            if bit_dk < ogle_bas_dk + ogle_suresi_dk + 5 or bas_dk > ogle_bit_dk:
                etkin_ogle = False
                uyarilar.append(
                    "Seçilen saat aralığı öğle yemeği penceresini kapsamadığı için öğle molası eklenmedi."
                )

        secili = uygun_adaylar[:maks_durak]
        fazla_adaylar = uygun_adaylar[maks_durak:]

        bulunan_cizelge: dict[str, Any] | None = None
        calisan_liste = list(secili)

        while True:
            durak_idleri = [m["id"] for m in calisan_liste]
            sirali_idler, _ = self.en_kisa_sirayi_bul(baslangic_id, durak_idleri, bitis_id)

            cizelge = self._cizelge_kur(
                baslangic_id=baslangic_id,
                bitis_id=bitis_id,
                sirali_duraklar=sirali_idler,
                baslangic_dk=bas_dk,
                bitis_dk=bit_dk,
                gun=gun,
                ogle_molasi_istiyor=etkin_ogle,
                ogle_suresi_dk=ogle_suresi_dk,
                ogle_baslangic_dk=ogle_bas_dk,
                ogle_bit_dk=ogle_bit_dk,
                yemek_tercihi=yemek_tercihi,
                ozel_kategori_sureleri=ozel_kategori_sureleri,
            ) if False else self._cizelge_kur(
                baslangic_id=baslangic_id,
                bitis_id=bitis_id,
                sirali_duraklar=sirali_idler,
                baslangic_dk=bas_dk,
                bitis_dk=bit_dk,
                gun=gun,
                ogle_molasi_istiyor=etkin_ogle,
                ogle_suresi_dk=ogle_suresi_dk,
                ogle_baslangic_dk=ogle_bas_dk,
                ogle_bitis_dk=ogle_bit_dk,
                yemek_tercihi=yemek_tercihi,
                ozel_kategori_sureleri=ozel_kategori_sureleri,
            )

            if not cizelge.get("gecerli") and 1 < len(durak_idleri) <= 6:
                en_iyi_alt: dict[str, Any] | None = None
                for perm in permutations(durak_idleri):
                    alt = self._cizelge_kur(
                        baslangic_id=baslangic_id,
                        bitis_id=bitis_id,
                        sirali_duraklar=list(perm),
                        baslangic_dk=bas_dk,
                        bitis_dk=bit_dk,
                        gun=gun,
                        ogle_molasi_istiyor=etkin_ogle,
                        ogle_suresi_dk=ogle_suresi_dk,
                        ogle_baslangic_dk=ogle_bas_dk,
                        ogle_bitis_dk=ogle_bit_dk,
                        yemek_tercihi=yemek_tercihi,
                        ozel_kategori_sureleri=ozel_kategori_sureleri,
                    )
                    if alt.get("gecerli"):
                        if (
                            en_iyi_alt is None
                            or alt["toplam_yurume_dk"] < en_iyi_alt["toplam_yurume_dk"]
                        ):
                            en_iyi_alt = alt
                if en_iyi_alt is not None:
                    cizelge = en_iyi_alt

            if cizelge.get("gecerli"):
                bulunan_cizelge = cizelge
                break

            if not calisan_liste:
                if etkin_ogle:
                    etkin_ogle = False
                    uyarilar.append(
                        "Kalan süre öğle molası için yetersiz olduğundan öğle molası çıkarıldı."
                    )
                    continue
                bulunan_cizelge = self._cizelge_kur(
                    baslangic_id=baslangic_id,
                    bitis_id=bitis_id,
                    sirali_duraklar=[],
                    baslangic_dk=bas_dk,
                    bitis_dk=bit_dk,
                    gun=gun,
                    ogle_molasi_istiyor=False,
                    ogle_suresi_dk=0,
                    ogle_baslangic_dk=ogle_bas_dk,
                    ogle_bitis_dk=ogle_bit_dk,
                    yemek_tercihi=yemek_tercihi,
                    ozel_kategori_sureleri=ozel_kategori_sureleri,
                )
                break

            cikarilan = calisan_liste.pop()
            sigmayan_yerler.append(
                {
                    "id": cikarilan["id"],
                    "ad": cikarilan["ad"],
                    "neden": "Seçilen gün içi saat aralığına veya açılış saatine sığmadı.",
                }
            )

        for mekan in fazla_adaylar:
            sigmayan_yerler.append(
                {
                    "id": mekan["id"],
                    "ad": mekan["ad"],
                    "neden": "Günlük gezi yoğunluğunu aşmamak için yedek listede tutuldu.",
                }
            )

        if sigmayan_yerler:
            adlar = ", ".join(s["ad"] for s in sigmayan_yerler[:4])
            ek = f" (+{len(sigmayan_yerler) - 4} yer daha)" if len(sigmayan_yerler) > 4 else ""
            uyarilar.append(f"Güne sığmayan yerler: {adlar}{ek}.")

        assert bulunan_cizelge is not None
        tum_uyarilar = list(dict.fromkeys(uyarilar + bulunan_cizelge.get("uyarilar", [])))

        return {
            "gun_no": 1,
            "gun_adi": gun,
            "gun_etiketi": GUN_ETIKETLERI.get(gun, gun),
            "baslangic_id": baslangic_id,
            "bitis_id": bitis_id,
            "baslangic_saati": baslangic_saati,
            "hedef_bitis_saati": bitis_saati,
            "donus_saati": bulunan_cizelge["donus_saati"],
            "toplam_yurume_dk": bulunan_cizelge["toplam_yurume_dk"],
            "toplam_mesafe_m": bulunan_cizelge["toplam_mesafe_m"],
            "toplam_mesafe_km": round(bulunan_cizelge["toplam_mesafe_km"], 2),
            "ogle_eklendi": bulunan_cizelge.get("ogle_eklendi", False),
            "adimlar": bulunan_cizelge["adimlar"],
            "kapali_elenenler": kapali_elenenler,
            "sigmayan_yerler": sigmayan_yerler,
            "uyarilar": tum_uyarilar,
        }

    def cok_gunlu_planla(
        self,
        baslangic_id: str = "eski_gar",
        bitis_id: str | None = None,
        baslangic_saati: str = "09:30",
        bitis_saati: str = "17:30",
        ilgi_alanlari: list[str] | None = None,
        gun_sayisi: int = 1,
        baslangic_gunu: str = "carsamba",
        ogle_molasi_istiyor: bool = True,
        ogle_suresi_dk: int = 60,
        ogle_pencere_baslangic: str = "12:00",
        ogle_pencere_bitis: str = "14:15",
        yemek_tercihi: str | None = None,
        haric_tutulanlar: list[str] | None = None,
        secili_mekan_idleri: list[str] | None = None,
        ozel_kategori_sureleri: dict[str, int] | None = None,
        tercih_agirliklari: dict[str, float] | None = None,
        maks_gunluk_durak: int = 5,
    ) -> dict[str, Any]:
        """
        Tek veya çok günlük Kocaeli (Gebze & Darıca) yürüyüş rotası oluşturur.
        - Çok günlük planlarda mekanlar coğrafi yakınlığa (Darıca <-> Eskihisar <-> Gebze)
          göre günlere bölünür, hiçbir mekan iki farklı günde tekrar edilmez.
        """
        gun_sayisi = max(1, min(5, int(gun_sayisi)))
        bas_id = self.baslangic_noktasi_coz(baslangic_id)
        bit_id = self.baslangic_noktasi_coz(bitis_id) if bitis_id else bas_id
        haric_set = set(haric_tutulanlar or [])

        if baslangic_gunu not in GUNLER:
            baslangic_gunu = "carsamba"
        bas_gun_idx = GUNLER.index(baslangic_gunu)

        if secili_mekan_idleri:
            adaylar = [
                self.gezilecek_yerler[mid]
                for mid in secili_mekan_idleri
                if mid in self.gezilecek_yerler and mid not in haric_set
            ]
        else:
            adaylar = self.ilgi_alanina_gore_mekanlar(
                ilgi_alanlari=ilgi_alanlari,
                haric_tutulanlar=haric_set,
                tercih_agirliklari=tercih_agirliklari,
                referans_baslangic_id=bas_id if gun_sayisi == 1 else None,
            )
            if gun_sayisi > 1 and len(adaylar) < gun_sayisi * 4:
                mevcut_idler = {m["id"] for m in adaylar}
                ekler = self.ilgi_alanina_gore_mekanlar(
                    ilgi_alanlari=None,
                    haric_tutulanlar=haric_set | mevcut_idler,
                    tercih_agirliklari=tercih_agirliklari,
                )
                adaylar.extend(ekler)

        if gun_sayisi == 1:
            gun_plani = self.tek_gun_planla(
                baslangic_id=bas_id,
                bitis_id=bit_id,
                baslangic_saati=baslangic_saati,
                bitis_saati=bitis_saati,
                aday_mekanlar=adaylar,
                gun=baslangic_gunu,
                ogle_molasi_istiyor=ogle_molasi_istiyor,
                ogle_suresi_dk=ogle_suresi_dk,
                ogle_pencere_baslangic=ogle_pencere_baslangic,
                ogle_pencere_bitis=ogle_pencere_bitis,
                yemek_tercihi=yemek_tercihi,
                ozel_kategori_sureleri=ozel_kategori_sureleri,
                maks_durak=maks_gunluk_durak,
            )
            gunler = [gun_plani]
        else:
            kullanilan_idler: set[str] = set()
            gunler = []
            havuz = list(adaylar[: gun_sayisi * maks_gunluk_durak + 4])
            # Boylama göre sıralama: Batı (Bayramoğlu/Darıca) -> Orta (Osmangazi/Tatlıkuyu) -> Doğu (Gebze/Eskihisar)
            havuz.sort(key=lambda m: (m["lon"], m["lat"]))
            dilim_boyutu = max(1, math.ceil(len(havuz) / gun_sayisi))

            for g in range(gun_sayisi):
                gun_adi = GUNLER[(bas_gun_idx + g) % 7]
                dilim = [
                    m
                    for m in havuz[g * dilim_boyutu : (g + 1) * dilim_boyutu]
                    if m["id"] not in kullanilan_idler
                ]
                yedek = [
                    m
                    for m in adaylar
                    if m["id"] not in kullanilan_idler and m["id"] not in {x["id"] for x in dilim}
                ]
                gun_adaylari = dilim + yedek
                gun_bitis = bit_id if g == gun_sayisi - 1 else bas_id

                gun_plani = self.tek_gun_planla(
                    baslangic_id=bas_id,
                    bitis_id=gun_bitis,
                    baslangic_saati=baslangic_saati,
                    bitis_saati=bitis_saati,
                    aday_mekanlar=gun_adaylari,
                    gun=gun_adi,
                    ogle_molasi_istiyor=ogle_molasi_istiyor,
                    ogle_suresi_dk=ogle_suresi_dk,
                    ogle_pencere_baslangic=ogle_pencere_baslangic,
                    ogle_pencere_bitis=ogle_pencere_bitis,
                    yemek_tercihi=yemek_tercihi,
                    ozel_kategori_sureleri=ozel_kategori_sureleri,
                    maks_durak=maks_gunluk_durak,
                )
                gun_plani["gun_no"] = g + 1
                for adim in gun_plani["adimlar"]:
                    if adim["tip"] == "durak":
                        kullanilan_idler.add(adim["id"])
                gunler.append(gun_plani)

        toplam_yurume_dk = sum(g["toplam_yurume_dk"] for g in gunler)
        toplam_mesafe_m = sum(g["toplam_mesafe_m"] for g in gunler)
        toplam_durak = sum(
            1 for g in gunler for a in g["adimlar"] if a["tip"] == "durak"
        )

        return {
            "sehir": self.veri["sehir"],
            "gun_sayisi": gun_sayisi,
            "baslangic_id": bas_id,
            "baslangic_adi": self.tum_noktalar[bas_id].get("ad", bas_id),
            "bitis_id": bit_id,
            "bitis_adi": self.tum_noktalar[bit_id].get("ad", bit_id),
            "baslangic_saati": baslangic_saati,
            "bitis_saati": bitis_saati,
            "ilgi_alanlari": ilgi_alanlari or [],
            "yemek_tercihi": yemek_tercihi,
            "ogle_molasi_istiyor": ogle_molasi_istiyor,
            "ogle_suresi_dk": ogle_suresi_dk,
            "ogle_pencere_baslangic": ogle_pencere_baslangic,
            "ogle_pencere_bitis": ogle_pencere_bitis,
            "toplam_durak": toplam_durak,
            "toplam_yurume_dk": toplam_yurume_dk,
            "toplam_mesafe_m": toplam_mesafe_m,
            "toplam_mesafe_km": round(toplam_mesafe_m / 1000.0, 2),
            "gunler": gunler,
        }

    # ------------------------------------------------------------------
    # Tamamlandı işaretleme ve kalan saatleri güncelleme
    # ------------------------------------------------------------------
    def kalan_saatleri_guncelle(
        self,
        gun_plani: dict[str, Any],
        tamamlanan_idler: set[str],
        yeni_su_anki_saat: str | None = None,
    ) -> dict[str, Any]:
        """Gezilen durakları tamamlandı işaretler; saat verildiyse kalan saatleri günceller."""
        guncel = json.loads(json.dumps(gun_plani, ensure_ascii=False))
        adimlar = guncel["adimlar"]

        son_tamamlanan_idx = 0
        for idx, adim in enumerate(adimlar):
            if adim["tip"] in ("durak", "ogle_yemegi") and adim["id"] in tamamlanan_idler:
                adim["tamamlandi"] = True
                son_tamamlanan_idx = idx
            elif adim["tip"] in ("durak", "ogle_yemegi"):
                adim["tamamlandi"] = False

        if yeni_su_anki_saat is None:
            return guncel

        saat_dk = saat_to_dk(yeni_su_anki_saat)
        for idx in range(son_tamamlanan_idx + 1, len(adimlar)):
            adim = adimlar[idx]
            varis = saat_dk + int(adim.get("onceki_yurume_dk", 0))
            ayrilis = varis + int(adim.get("kalis_dk", 0))
            adim["varis_dk"] = varis
            adim["ayrilis_dk"] = ayrilis
            adim["varis"] = dk_to_saat(varis)
            adim["ayrilis"] = dk_to_saat(ayrilis)
            saat_dk = ayrilis

        if adimlar:
            guncel["donus_saati"] = adimlar[-1]["varis"]
            if adimlar[-1]["varis_dk"] > saat_to_dk(guncel["hedef_bitis_saati"]):
                guncel["uyarilar"].append(
                    f"Güncel saatle dönüş {guncel['donus_saati']} oluyor ve hedef bitişi "
                    f"({guncel['hedef_bitis_saati']}) aşıyor; 'Gün Ortasında Yeniden Planla' önerilir."
                )
        return guncel

    # ------------------------------------------------------------------
    # Gün ortasında yeni plan (o anki konum ve saatten)
    # ------------------------------------------------------------------
    def gun_ortasi_yeniden_planla(
        self,
        mevcut_konum_id: str,
        mevcut_saat: str,
        bitis_id: str,
        bitis_saati: str,
        tamamlanan_idler: list[str],
        ilgi_alanlari: list[str] | None = None,
        gun: str = "carsamba",
        ogle_yapildi_mi: bool = False,
        ogle_suresi_dk: int = 60,
        yemek_tercihi: str | None = None,
        ozel_kategori_sureleri: dict[str, int] | None = None,
    ) -> dict[str, Any]:
        """Kullanıcının o anki konumu ve saati yeni başlangıç olur; tamamlanan yerler çıkarılır."""
        mevcut_dk = saat_to_dk(mevcut_saat)
        ogle_istiyor = (not ogle_yapildi_mi) and (mevcut_dk <= 13 * 60 + 45)
        ogle_bas = max(mevcut_dk, 12 * 60)
        ogle_bit = max(ogle_bas + 15, 14 * 60 + 30)

        plan = self.cok_gunlu_planla(
            baslangic_id=mevcut_konum_id,
            bitis_id=bitis_id,
            baslangic_saati=mevcut_saat,
            bitis_saati=bitis_saati,
            ilgi_alanlari=ilgi_alanlari,
            gun_sayisi=1,
            baslangic_gunu=gun,
            ogle_molasi_istiyor=ogle_istiyor,
            ogle_suresi_dk=ogle_suresi_dk,
            ogle_pencere_baslangic=dk_to_saat(ogle_bas),
            ogle_pencere_bitis=dk_to_saat(ogle_bit),
            yemek_tercihi=yemek_tercihi,
            haric_tutulanlar=tamamlanan_idler,
            ozel_kategori_sureleri=ozel_kategori_sureleri,
        )
        plan["yeniden_planlandi"] = True
        plan["tamamlanan_cikarilan_idler"] = list(tamamlanan_idler)
        return plan


_TEKIL_MOTOR: IzmitRotaMotoru | None = None


def rota_motoru_al() -> IzmitRotaMotoru:
    global _TEKIL_MOTOR
    if _TEKIL_MOTOR is None:
        _TEKIL_MOTOR = IzmitRotaMotoru()
    return _TEKIL_MOTOR
