"""
İzmit Rota Planlayıcı — 9 Zorunlu Kod Kontrolü & Güvenlik Testleri.

Kapsam: Kocaeli / İzmit
1. Başlangıç ve bitiş
2. Saat aralığı
3. Kapalı mekan
4. Uydurma mekan
5. Öğle molası
6. Yemek önerisi (katalog + <= 10 dk)
7. Anlatılan sayılar
8. Birkaç gün (tekrarsızlık + günlük saat aralığı)
9. Yeniden plan (tamamlananlar hariç + güncel saatten başlangıç)
+ 5 mekan kesin 49 dk TSP testi, harita XSS/Leaflet testi, gizlilik denetimi ve Streamlit AppTest
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Any

PROJE_KOKU = Path(__file__).resolve().parent.parent
if str(PROJE_KOKU) not in sys.path:
    sys.path.insert(0, str(PROJE_KOKU))

from llm_orkestrasyon import (
    GeziIstegiSemasi,
    alternatif_kisit_uygula,
    anlatilan_sayilari_dogrula,
    tam_plan_uret,
)
from rota_motoru import IzmitRotaMotoru, rota_motoru_al, saat_to_dk


def plani_denetle(
    sonuc: dict[str, Any],
    motor: IzmitRotaMotoru | None = None,
    beklenen_tamamlanan_haric: list[str] | None = None,
    beklenen_baslangic_saati: str | None = None,
) -> dict[str, dict[str, Any]]:
    """9 zorunlu kalite kontrolünü deterministik olarak uygular."""
    m = motor or rota_motoru_al()
    plan = sonuc["plan"]
    anlatim = sonuc.get("anlatim", "")
    istek = sonuc.get("istek", {})

    gecerli_baslangic = m.baslangic_noktasi_coz(istek.get("baslangic_noktasi", plan["baslangic_id"]))
    gecerli_bitis = m.baslangic_noktasi_coz(
        istek.get("bitis_noktasi") or istek.get("baslangic_noktasi") or plan["bitis_id"]
    )
    istenen_bitis_dk = saat_to_dk(plan["bitis_saati"])

    rapor: dict[str, dict[str, Any]] = {}

    # 1) Başlangıç ve bitiş
    bb_hatalar: list[str] = []
    for idx, gun in enumerate(plan["gunler"]):
        adimlar = gun["adimlar"]
        if not adimlar:
            bb_hatalar.append(f"Gün {gun['gun_no']} boş.")
            continue
        if adimlar[0]["id"] != gecerli_baslangic:
            bb_hatalar.append(
                f"Gün {gun['gun_no']} başlangıcı hatalı: {adimlar[0]['id']} != {gecerli_baslangic}"
            )
        beklenen_gun_bitis = gecerli_bitis if idx == len(plan["gunler"]) - 1 else gecerli_baslangic
        if adimlar[-1]["id"] != beklenen_gun_bitis:
            bb_hatalar.append(
                f"Gün {gun['gun_no']} bitişi hatalı: {adimlar[-1]['id']} != {beklenen_gun_bitis}"
            )
    rapor["baslangic_ve_bitis"] = {"gecti": not bb_hatalar, "hatalar": bb_hatalar}

    # 2) Saat aralığı
    saat_hatalar: list[str] = []
    for gun in plan["gunler"]:
        donus_dk = saat_to_dk(gun["donus_saati"])
        if donus_dk > istenen_bitis_dk:
            saat_hatalar.append(
                f"Gün {gun['gun_no']} dönüş saati ({gun['donus_saati']}) hedef bitişi "
                f"({plan['bitis_saati']}) aşıyor."
            )
        onceki_ayrilis = -1
        for adim in gun["adimlar"]:
            if adim["varis_dk"] < onceki_ayrilis:
                saat_hatalar.append(
                    f"Gün {gun['gun_no']} {adim['ad']} varışı ({adim['varis']}) önceki ayrılıştan önce."
                )
            onceki_ayrilis = adim["ayrilis_dk"]
    rapor["saat_araligi"] = {"gecti": not saat_hatalar, "hatalar": saat_hatalar}

    # 3) Kapalı mekan
    kapali_hatalar: list[str] = []
    for gun in plan["gunler"]:
        gun_adi = gun["gun_adi"]
        for adim in gun["adimlar"]:
            if adim["tip"] == "durak":
                mekan = m.gezilecek_yerler.get(adim["id"])
                if not mekan:
                    continue
                durum, ac_dk, kap_dk = m.mekan_acilis_durumu(mekan, gun_adi)
                if durum == "kapali":
                    kapali_hatalar.append(f"{adim['ad']} {gun_adi} günü kapalı!")
                elif durum == "acik" and ac_dk is not None and kap_dk is not None:
                    if adim["varis_dk"] < ac_dk or adim["ayrilis_dk"] > kap_dk:
                        kapali_hatalar.append(
                            f"{adim['ad']} saat dışı planlanmış: {adim['varis']}-{adim['ayrilis']}"
                        )
    rapor["kapali_mekan"] = {"gecti": not kapali_hatalar, "hatalar": kapali_hatalar}

    # 4) Uydurma mekan
    uydurma_hatalar: list[str] = []
    for gun in plan["gunler"]:
        for adim in gun["adimlar"]:
            if adim["tip"] == "durak" and adim["id"] not in m.gezilecek_yerler:
                uydurma_hatalar.append(f"Katalog dışı durak: {adim['id']}")
            if adim["tip"] in ("baslangic", "bitis") and adim["id"] not in m.tum_noktalar:
                uydurma_hatalar.append(f"Katalog dışı uç nokta: {adim['id']}")
            if adim["tip"] == "ogle_yemegi":
                for r in adim.get("restoran_onerileri", []):
                    if r["id"] not in m.yemek_yerleri:
                        uydurma_hatalar.append(f"Katalog dışı restoran: {r['id']}")
    rapor["uydurma_mekan"] = {"gecti": not uydurma_hatalar, "hatalar": uydurma_hatalar}

    # 5) Öğle molası
    ogle_hatalar: list[str] = []
    pencere_bas = saat_to_dk(plan.get("ogle_pencere_baslangic", "12:00"))
    pencere_bit = saat_to_dk(plan.get("ogle_pencere_bitis", "14:15"))
    for gun in plan["gunler"]:
        for adim in gun["adimlar"]:
            if adim["tip"] == "ogle_yemegi":
                if not (pencere_bas <= adim["varis_dk"] <= pencere_bit):
                    ogle_hatalar.append(
                        f"Gün {gun['gun_no']} öğle molası ({adim['varis']}) "
                        f"istenen aralığın ({plan['ogle_pencere_baslangic']}-{plan['ogle_pencere_bitis']}) dışında."
                    )
    rapor["ogle_molasi"] = {"gecti": not ogle_hatalar, "hatalar": ogle_hatalar}

    # 6) Yemek önerisi (listede var + en çok 10 dk uzaklık)
    yemek_hatalar: list[str] = []
    for gun in plan["gunler"]:
        for adim in gun["adimlar"]:
            if adim["tip"] == "ogle_yemegi":
                ref_id = adim["referans_durak_id"]
                oneriler = adim.get("restoran_onerileri", [])
                if not oneriler:
                    yemek_hatalar.append(f"Gün {gun['gun_no']} için restoran önerisi yok.")
                for o in oneriler:
                    if o["id"] not in m.yemek_yerleri:
                        yemek_hatalar.append(f"Önerilen restoran listede yok: {o['id']}")
                        continue
                    gercek_dk, _ = m.yurume_bilgisi(ref_id, o["id"])
                    if gercek_dk > 10:
                        yemek_hatalar.append(
                            f"{o['ad']} referans duraktan {gercek_dk} dk (>10 dk) uzakta."
                        )
    rapor["yemek_onerisi"] = {"gecti": not yemek_hatalar, "hatalar": yemek_hatalar}

    # 7) Anlatılan sayılar
    if anlatim:
        sayilar_ok, sayi_hatalari = anlatilan_sayilari_dogrula(anlatim, plan)
    else:
        sayilar_ok, sayi_hatalari = True, []
    rapor["anlatilan_sayilar"] = {"gecti": sayilar_ok, "hatalar": sayi_hatalari}

    # 8) Birkaç gün
    cok_gun_hatalar: list[str] = []
    gorulen_duraklar: set[str] = set()
    for gun in plan["gunler"]:
        if saat_to_dk(gun["donus_saati"]) > saat_to_dk(gun["hedef_bitis_saati"]):
            cok_gun_hatalar.append(f"Gün {gun['gun_no']} saat aralığını aşıyor.")
        for adim in gun["adimlar"]:
            if adim["tip"] == "durak":
                if adim["id"] in gorulen_duraklar:
                    cok_gun_hatalar.append(f"{adim['ad']} birden fazla günde tekrar ediyor.")
                gorulen_duraklar.add(adim["id"])
    rapor["birkac_gun"] = {"gecti": not cok_gun_hatalar, "hatalar": cok_gun_hatalar}

    # 9) Yeniden plan
    yeniden_hatalar: list[str] = []
    if beklenen_tamamlanan_haric:
        haric_set = set(beklenen_tamamlanan_haric)
        for gun in plan["gunler"]:
            for adim in gun["adimlar"]:
                if adim["tip"] == "durak" and adim["id"] in haric_set:
                    yeniden_hatalar.append(f"Tamamlanan durak ({adim['ad']}) yeni planda tekrar var!")
    if beklenen_baslangic_saati:
        ilk_saat = plan["gunler"][0]["adimlar"][0]["varis"]
        if ilk_saat != beklenen_baslangic_saati:
            yeniden_hatalar.append(
                f"Yeniden plan başlangıç saati ({ilk_saat}) güncel saatle ({beklenen_baslangic_saati}) eşleşmiyor."
            )
    rapor["yeniden_plan"] = {"gecti": not yeniden_hatalar, "hatalar": yeniden_hatalar}

    return rapor


# ----------------------------------------------------------------------
# Pytest Birim Testleri (Kocaeli / İzmit)
# ----------------------------------------------------------------------
def test_izmit_en_kisa_siralama_dogrulugu() -> None:
    """5 İzmit mekanı için 120 sıra içinde kesin en kısa yürüme 49 dk olmalı."""
    motor = rota_motoru_al()
    bes_mekan = [
        "saat_kulesi",
        "arkeoloji_muzesi",
        "sirri_pasa_konagi",
        "seka_kagit_muzesi",
        "kasri_humayun",
    ]
    sira, toplam_dk = motor.en_kisa_sirayi_bul("eski_gar", bes_mekan, "eski_gar")
    assert toplam_dk == 49
    assert len(sira) == 5


def test_pazartesi_kapali_muzeler_eklenmez() -> None:
    """Pazartesi kapalı olan müzeler plana dahil edilmemeli, uyarı üretilmeli."""
    sonuc = tam_plan_uret(
        "Pazartesi sabah 09:30'da İzmit Eski Gar'dayım, 17:00'de döneceğim. Müzeleri ve tarihi yapıları görmek istiyorum.",
        saglayici="yerel",
    )
    rapor = plani_denetle(sonuc)
    assert all(k["gecti"] for k in rapor.values()), rapor
    durak_idleri = [
        a["id"] for a in sonuc["plan"]["gunler"][0]["adimlar"] if a["tip"] == "durak"
    ]
    for kapali_muze in ("arkeoloji_muzesi", "seka_kagit_muzesi", "kasri_humayun", "sirri_pasa_konagi"):
        assert kapali_muze not in durak_idleri
    assert sonuc["plan"]["gunler"][0]["kapali_elenenler"]


def test_bilinmeyen_acilis_saati_uyarisi_uydurma_yok() -> None:
    """Açılış saati OSM'de kayıtlı olmayan mekanlar için 'açılış saati bilinmiyor' yazmalı."""
    motor = rota_motoru_al()
    plan = motor.cok_gunlu_planla(
        baslangic_id="eski_gar",
        bitis_id="eski_gar",
        baslangic_saati="09:30",
        bitis_saati="16:00",
        secili_mekan_idleri=["orhan_gazi_camii", "saat_kulesi"],
        ogle_molasi_istiyor=False,
    )
    uyarilar_birlesik = " ".join(plan["gunler"][0]["uyarilar"]).lower()
    assert "açılış saati bilinmiyor" in uyarilar_birlesik


def test_alternatif_plan_daha_az_muze_daha_cok_park() -> None:
    """Ek Hedef 3: 'daha az müze, daha çok park' kısıt güncellemesi ve yer çıkarma."""
    motor = rota_motoru_al()
    ilk = GeziIstegiSemasi(
        baslangic_noktasi="İzmit Eski Gar",
        baslangic_saati="09:30",
        bitis_saati="17:30",
        ilgi_alanlari=["müze", "tarihi yapı"],
    )
    guncel = alternatif_kisit_uygula(
        ilk, "Daha az müze, daha çok park olsun. Seka Kağıt Müzesi'ni çıkar.", motor=motor
    )
    sonuc = tam_plan_uret("", motor=motor, istek_override=guncel, saglayici="yerel")
    rapor = plani_denetle(sonuc)
    assert all(k["gecti"] for k in rapor.values()), rapor
    duraklar = [a for a in sonuc["plan"]["gunler"][0]["adimlar"] if a["tip"] == "durak"]
    assert all(d["id"] != "seka_kagit_muzesi" for d in duraklar)
    assert any(d["kategori"] == "park_ve_sahil" for d in duraklar)


def test_iki_gunluk_plan_tekrarsiz() -> None:
    """Ek Hedef 1: 2 günlük İzmit rotasında hiçbir mekan iki kez tekrar etmemeli."""
    sonuc = tam_plan_uret(
        "İzmit'te 2 günlük gezi yapacağım. Fethiye Caddesi'nde konaklıyorum. Her gün 09:30-17:30 arası müze, tarihi yapı ve parkları gezmek istiyorum.",
        saglayici="yerel",
    )
    rapor = plani_denetle(sonuc)
    assert sonuc["plan"]["gun_sayisi"] == 2
    assert all(k["gecti"] for k in rapor.values()), rapor


def test_gun_ortasi_yeniden_planlama() -> None:
    """Ek Hedef 5: O anki konum ve saatten tamamlananları çıkararak yeniden planlama."""
    motor = rota_motoru_al()
    tamamlananlar = ["arkeoloji_muzesi", "seka_kagit_muzesi", "saat_kulesi"]
    yeni_plan = motor.gun_ortasi_yeniden_planla(
        mevcut_konum_id="saat_kulesi",
        mevcut_saat="13:30",
        bitis_id="eski_gar",
        bitis_saati="17:30",
        tamamlanan_idler=tamamlananlar,
        ilgi_alanlari=["tarihi yapı", "cami", "park"],
        gun="carsamba",
        ogle_yapildi_mi=True,
    )
    sonuc = {
        "istek": {"baslangic_noktasi": "saat_kulesi", "bitis_noktasi": "eski_gar"},
        "plan": yeni_plan,
        "anlatim": "",
    }
    rapor = plani_denetle(
        sonuc,
        motor=motor,
        beklenen_tamamlanan_haric=tamamlananlar,
        beklenen_baslangic_saati="13:30",
    )
    assert all(k["gecti"] for k in rapor.values()), rapor


def test_her_mekanda_10_dk_icinde_restoran_var() -> None:
    """İzmit'teki tüm duraklar ve başlangıç noktaları 10 dk yürüme içinde en az 2 restorana sahip olmalı."""
    motor = rota_motoru_al()
    for nokta_id in list(motor.baslangic_noktalari.keys()) + list(motor.gezilecek_yerler.keys()):
        oneriler = motor.yemek_yeri_oner(nokta_id, maks_yurume_dk=10, adet=3)
        assert len(oneriler) >= 2, f"{nokta_id} için 10 dk içinde yeterli restoran yok!"


def test_harita_html_uretimi_ve_xss_korumasi() -> None:
    """Leaflet harita çıktısı geçerli olmalı ve zararlı script etiketlerini kaçırmalı."""
    from app import harita_html_uret

    sahte_plan = {
        "adimlar": [
            {
                "tip": "baslangic",
                "id": "eski_gar",
                "ad": "Eski Gar </script><script>alert(1)</script>",
                "varis": "09:30",
                "ayrilis": "09:30",
                "kalis_dk": 0,
                "onceki_yurume_dk": 0,
                "onceki_mesafe_m": 0,
                "lat": 40.7615,
                "lon": 29.9182,
                "acilis_notu": "<b>Test</b>",
            }
        ]
    }
    html_cikti = harita_html_uret(sahte_plan, set())
    assert "leaflet" in html_cikti.lower()
    assert "tile.openstreetmap.org" in html_cikti
    assert "</script><script>alert(1)" not in html_cikti
    assert "&lt;b&gt;Test&lt;/b&gt;" in html_cikti


def test_gizlilik_ve_guvenlik_denetimi() -> None:
    """Depoda gizli anahtar, kişisel yol veya ücretli servis kalıntısı bulunmamalı."""
    win_kok_1 = "C:" + "\\\\Users\\\\"
    win_kok_2 = "c:" + "/users/"
    yasak_desenler = [
        re.compile("AIza" + r"Sy[0-9A-Za-z_-]{20,}"),
        re.compile("gsk" + r"_[0-9A-Za-z]{20,}"),
        re.compile("sk" + r"-[0-9A-Za-z]{20,}"),
        re.compile(win_kok_1, re.IGNORECASE),
        re.compile(win_kok_2, re.IGNORECASE),
    ]
    assert not (PROJE_KOKU / "CLAUDE.md").exists()
    assert not (PROJE_KOKU / ".claude").exists()

    taranacak_uzantilar = {".py", ".md", ".json", ".txt", ".example"}
    for dosya in PROJE_KOKU.rglob("*"):
        if not dosya.is_file():
            continue
        if any(parca in {".git", "__pycache__", ".pytest_cache", ".venv", "venv"} for parca in dosya.parts):
            continue
        if dosya.suffix.lower() not in taranacak_uzantilar:
            continue
        icerik = dosya.read_text(encoding="utf-8", errors="ignore")
        for desen in yasak_desenler:
            assert not desen.search(icerik), f"{dosya.name} içinde gizli/kişisel veri deseni bulundu: {desen.pattern}"


def test_streamlit_arayuz_ve_harita_hatasiz_acilir() -> None:
    """Streamlit uygulaması ve İzmit harita bileşeni çalışma zamanı hatası olmadan açılmalı."""
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(str(PROJE_KOKU / "app.py"), default_timeout=25).run()
    assert not at.exception, f"Streamlit arayüz hatası: {at.exception}"
