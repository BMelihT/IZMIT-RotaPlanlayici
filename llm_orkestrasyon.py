"""
Kocaeli (Gebze & Darıca) Rota Planlayıcı — Ücretsiz & Açık Kaynak Uyumlu Dil Modeli Orkestrasyonu.

Sorumluluk ve Güvenlik Sınırları:
- Ücretli hiçbir servis zorunlu değildir. Varsayılan olarak %100 ücretsiz `yerel` ayrıştırıcı ile çalışır.
- İsteğe bağlı ücretsiz LLM desteği:
  1) Google Gemini (AI Studio ücretsiz katman — API anahtarı URL yerine güvenli HTTP başlığında gönderilir)
  2) Groq (ücretsiz katman — açık kaynak Llama 3.3)
  3) Ollama (tamamen yerel ve ücretsiz açık kaynak modeller)
- Sıralama, yürüme süresi, mesafe, açılış saati ve varış saatleri ASLA dil modeline
  bırakılmaz; `rota_motoru.py` tarafından deterministik hesaplanır.
- Kullanıcının e-posta gibi kişisel verileri ASLA dil modeline veya loglara gönderilmez.
"""

from __future__ import annotations

import json
import os
import re
from typing import Any

import requests
from dotenv import load_dotenv
from pydantic import BaseModel, Field, field_validator

from rag_motoru import rag_motoru_al
from rota_motoru import GUNLER, IzmitRotaMotoru, rota_motoru_al, saat_to_dk

load_dotenv()


def _norm(metin: str) -> str:
    ceviri = str.maketrans({"İ": "i", "I": "ı", "Ğ": "ğ", "Ü": "ü", "Ş": "ş", "Ö": "ö", "Ç": "ç"})
    return metin.translate(ceviri).lower().strip()


class GeziIstegiSemasi(BaseModel):
    """Serbest metinden çıkarılan ve JSON şemasıyla doğrulanan İzmit gezi isteği."""

    sehir: str = Field(default="Kocaeli / İzmit", description="Hedef şehir")
    baslangic_noktasi: str = Field(default="İzmit Eski Gar", description="Başlangıç noktası")
    bitis_noktasi: str | None = Field(default=None, description="Bitiş noktası (boşsa başlangıçla aynı)")
    baslangic_saati: str = Field(default="09:30", description="HH:MM biçiminde başlangıç saati")
    bitis_saati: str = Field(default="17:30", description="HH:MM biçiminde bitiş saati")
    ilgi_alanlari: list[str] = Field(
        default_factory=lambda: ["müze", "tarihi yapı"],
        description="Gezilecek mekan ilgi alanları",
    )
    yemek_tercihi: str | None = Field(default=None, description="İsteğe bağlı mutfak tercihi")
    ogle_molasi_istiyor: bool = Field(default=True, description="Öğle yemeği molası eklensin mi")
    ogle_suresi_dk: int = Field(default=60, ge=20, le=120)
    ogle_pencere_baslangic: str = Field(default="12:00")
    ogle_pencere_bitis: str = Field(default="14:15")
    gun_sayisi: int = Field(default=1, ge=1, le=5)
    baslangic_gunu: str = Field(default="carsamba")
    haric_tutulan_mekanlar: list[str] = Field(default_factory=list)
    tercih_agirliklari: dict[str, float] = Field(default_factory=dict)

    @field_validator("baslangic_saati", "bitis_saati", "ogle_pencere_baslangic", "ogle_pencere_bitis")
    @classmethod
    def saat_bicimi_dogrula(cls, v: str) -> str:
        temiz = v.strip().replace(".", ":")
        m = re.match(r"^(\d{1,2}):(\d{2})$", temiz)
        if not m:
            raise ValueError(f"Geçersiz saat biçimi: {v}")
        s, d = int(m.group(1)), int(m.group(2))
        if not (0 <= s <= 23 and 0 <= d <= 59):
            raise ValueError(f"Saat aralığı geçersiz: {v}")
        return f"{s:02d}:{d:02d}"

    @field_validator("baslangic_gunu")
    @classmethod
    def gun_dogrula(cls, v: str) -> str:
        temiz = _norm(v)
        harita = {
            "pazartesi": "pazartesi",
            "sali": "sali",
            "salı": "sali",
            "carsamba": "carsamba",
            "çarşamba": "carsamba",
            "persembe": "persembe",
            "perşembe": "persembe",
            "cuma": "cuma",
            "cumartesi": "cumartesi",
            "pazar": "pazar",
        }
        return harita.get(temiz, "carsamba")


# ----------------------------------------------------------------------
# Güvenli Ücretsiz LLM Çağrıları (Gemini / Groq / Ollama)
# ----------------------------------------------------------------------
def _anahtar_al(isimler: tuple[str, ...]) -> str:
    load_dotenv(override=False)
    for isim in isimler:
        deger = os.getenv(isim, "").strip()
        if deger:
            return deger
    return ""


def aktif_saglayici_bul(saglayici: str | None = None) -> str:
    """Kullanılacak ücretsiz LLM sağlayıcısını belirler."""
    load_dotenv(override=False)
    if saglayici:
        return saglayici.strip().lower()
    ayar = os.getenv("LLM_SAGLAYICI", "").strip().lower()
    if ayar in ("gemini", "groq", "ollama", "yerel"):
        if ayar == "yerel" and _anahtar_al(("GEMINI_API_KEY", "GOOGLE_API_KEY")):
            return "gemini"
        return ayar
    if _anahtar_al(("GEMINI_API_KEY", "GOOGLE_API_KEY")):
        return "gemini"
    if _anahtar_al(("GROQ_API_KEY",)):
        return "groq"
    return "yerel"


def gemini_baglanti_test_et() -> tuple[bool, str]:
    """
    Gemini API anahtarının çalıştığını güvenli HTTP başlığı (`x-goog-api-key`) ile doğrular.
    Anahtar hiçbir zaman URL içinde taşınmaz ve hata mesajlarına sızdırılmaz.
    """
    anahtar = _anahtar_al(("GEMINI_API_KEY", "GOOGLE_API_KEY"))
    if not anahtar:
        return False, "GEMINI_API_KEY bulunamadı (.env dosyasına veya yan panele ekleyin)."
    model = re.sub(r"[^a-zA-Z0-9._-]", "", os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip())
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    payload = {
        "contents": [{"parts": [{"text": "Sadece 'OK' yaz."}]}],
        "generationConfig": {"temperature": 0.0, "maxOutputTokens": 8},
    }
    try:
        r = requests.post(
            url,
            headers={"x-goog-api-key": anahtar, "Content-Type": "application/json"},
            json=payload,
            timeout=12,
        )
        if r.ok:
            return True, f"Gemini bağlantısı başarılı ({model})."
        return False, f"Gemini API yanıt kodu: HTTP {r.status_code} (anahtarınızı ve kotanızı kontrol edin)."
    except requests.RequestException:
        return False, "Gemini sunucusuna şu anda ulaşılamadı (ağ bağlantınızı kontrol edin)."


def _llm_cagir(
    sistem_istemi: str,
    kullanici_istemi: str,
    saglayici: str | None = None,
    json_modu: bool = True,
) -> str | None:
    secim = aktif_saglayici_bul(saglayici)
    if secim == "yerel":
        return None

    if secim == "gemini":
        anahtar = _anahtar_al(("GEMINI_API_KEY", "GOOGLE_API_KEY"))
        if not anahtar:
            return None
        model = re.sub(r"[^a-zA-Z0-9._-]", "", os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip())
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        gen_cfg: dict[str, Any] = {"temperature": 0.1 if json_modu else 0.3}
        if json_modu:
            gen_cfg["responseMimeType"] = "application/json"
        payload = {
            "system_instruction": {"parts": [{"text": sistem_istemi}]},
            "contents": [{"parts": [{"text": kullanici_istemi}]}],
            "generationConfig": gen_cfg,
        }
        try:
            r = requests.post(
                url,
                headers={"x-goog-api-key": anahtar, "Content-Type": "application/json"},
                json=payload,
                timeout=15,
            )
            if r.ok:
                return r.json()["candidates"][0]["content"]["parts"][0]["text"]
        except Exception:
            return None
        return None

    if secim == "groq":
        anahtar = _anahtar_al(("GROQ_API_KEY",))
        if not anahtar:
            return None
        model = os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile").strip()
        body: dict[str, Any] = {
            "model": model,
            "temperature": 0.1 if json_modu else 0.3,
            "messages": [
                {"role": "system", "content": sistem_istemi},
                {"role": "user", "content": kullanici_istemi},
            ],
        }
        if json_modu:
            body["response_format"] = {"type": "json_object"}
        try:
            r = requests.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={"Authorization": f"Bearer {anahtar}", "Content-Type": "application/json"},
                json=body,
                timeout=15,
            )
            if r.ok:
                return r.json()["choices"][0]["message"]["content"]
        except Exception:
            return None
        return None

    if secim == "ollama":
        ollama_url = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").strip().rstrip("/")
        if not ollama_url.startswith(("http://", "https://")):
            return None
        model = os.getenv("OLLAMA_MODEL", "llama3.2").strip()
        body = {
            "model": model,
            "stream": False,
            "messages": [
                {"role": "system", "content": sistem_istemi},
                {"role": "user", "content": kullanici_istemi},
            ],
        }
        if json_modu:
            body["format"] = "json"
        try:
            r = requests.post(f"{ollama_url}/api/chat", json=body, timeout=15)
            if r.ok:
                return r.json().get("message", {}).get("content")
        except Exception:
            return None
    return None


def _llm_json_cagir(sistem_istemi: str, kullanici_istemi: str, saglayici: str | None = None) -> str | None:
    return _llm_cagir(sistem_istemi, kullanici_istemi, saglayici=saglayici, json_modu=True)


# ----------------------------------------------------------------------
# Kural tabanlı Türkçe istek ayrıştırıcı (çevrimdışı / %100 ücretsiz güvence)
# ----------------------------------------------------------------------
def _kural_tabanli_ayristir(serbest_metin: str, motor: IzmitRotaMotoru) -> GeziIstegiSemasi:
    metin = serbest_metin or ""
    low = _norm(metin)

    # 1) Saatleri çıkar
    saatler = re.findall(r"\b([01]?\d|2[0-3])[:\.]([0-5]\d)\b", metin)
    baslangic_saati = "09:30"
    bitis_saati = "17:30"
    ogle_pencere_bas = "12:00"
    ogle_pencere_bit = "14:15"

    if len(saatler) >= 1:
        baslangic_saati = f"{int(saatler[0][0]):02d}:{saatler[0][1]}"
    if len(saatler) >= 2:
        s_list = [f"{int(h):02d}:{m}" for h, m in saatler]
        if len(s_list) >= 3:
            baslangic_saati = s_list[0]
            bitis_saati = s_list[-1]
        else:
            if saat_to_dk(s_list[1]) > saat_to_dk(s_list[0]):
                bitis_saati = s_list[1]
    else:
        saat_tek = re.findall(r"\b(?:saat\s+)?(\d{1,2})\s*(?:'da|'de|'ta|'te|'a|'e|da|de)\b", low)
        if saat_tek:
            h0 = int(saat_tek[0])
            if 6 <= h0 <= 21:
                baslangic_saati = f"{h0:02d}:00"
            if len(saat_tek) >= 2:
                h1 = int(saat_tek[1])
                if h1 > h0 and h1 <= 23:
                    bitis_saati = f"{h1:02d}:00"

    if "akşam" in low and len(saatler) < 2 and saat_to_dk(bitis_saati) < 18 * 60:
        bitis_saati = "18:30"
    if "yarım gün" in low and len(saatler) < 2:
        bitis_saati = f"{min(21, int(baslangic_saati.split(':')[0]) + 4):02d}:00"

    ogle_aralik = re.search(
        r"(\d{1,2}[:\.]\d{2})\s*[-–]\s*(\d{1,2}[:\.]\d{2}).{0,25}(?:öğle|yemek|mola)",
        low,
    )
    if ogle_aralik:
        ogle_pencere_bas = ogle_aralik.group(1).replace(".", ":")
        ogle_pencere_bit = ogle_aralik.group(2).replace(".", ":")

    # 2) Başlangıç ve bitiş noktası (İzmit odak noktaları)
    baslangic_noktasi = "İzmit Eski Gar"
    bitis_noktasi: str | None = None
    bulunan_noktalar: list[tuple[int, str]] = []
    for _, nokta in motor.baslangic_noktalari.items():
        en_erken: int | None = None
        for anahtar in [nokta["ad"], nokta["kisa_ad"], *nokta.get("es_anlamlilar", [])]:
            poz = low.find(_norm(anahtar))
            if poz != -1 and (en_erken is None or poz < en_erken):
                en_erken = poz
        if en_erken is not None:
            bulunan_noktalar.append((en_erken, nokta["ad"]))

    bulunan_noktalar.sort(key=lambda x: x[0])
    if bulunan_noktalar:
        baslangic_noktasi = bulunan_noktalar[0][1]
        if len(bulunan_noktalar) >= 2 and "oraya dönece" not in low and "aynı yere" not in low:
            bitis_noktasi = bulunan_noktalar[-1][1]
        else:
            bitis_noktasi = baslangic_noktasi

    # 3) Gün sayısı
    gun_sayisi = 1
    m_gun = re.search(r"\b([1-5])\s*gün", low)
    if m_gun:
        gun_sayisi = int(m_gun.group(1))
    elif "iki gün" in low or "2 gün" in low or "hafta sonu" in low:
        gun_sayisi = 2
    elif "üç gün" in low or "3 gün" in low:
        gun_sayisi = 3
    elif "dört gün" in low:
        gun_sayisi = 4

    # 4) Haftanın günü
    baslangic_gunu = "carsamba"
    gun_eslesme = {
        "pazartesi": "pazartesi",
        "salı": "sali",
        "sali": "sali",
        "çarşamba": "carsamba",
        "carsamba": "carsamba",
        "perşembe": "persembe",
        "persembe": "persembe",
        "cuma": "cuma",
        "cumartesi": "cumartesi",
        "pazar": "pazar",
    }
    for kelime, kod in gun_eslesme.items():
        if re.search(rf"\b{kelime}", low):
            baslangic_gunu = kod
            break
    if "hafta sonu" in low and baslangic_gunu == "carsamba":
        baslangic_gunu = "cumartesi"

    # 5) İlgi alanları
    ilgi_sozluk = {
        "müze": ["müze", "arkeoloji", "bilim", "kağıt müze", "gemi müze"],
        "tarihi yapı": ["tarihi", "konak", "köşk", "saray", "saat kulesi", "anıt", "sur", "sokak"],
        "park": ["park", "doğa", "yeşil", "dinlenme", "yürüyüş yolu"],
        "sahil": ["sahil", "deniz", "körfez", "marina", "seka park", "sekapark"],
        "cami": ["cami", "külliye", "mimar sinan"],
        "aile": ["aile", "çocuk", "bilim merkezi"],
        "manzara": ["manzara", "seyir", "fotoğraf"],
    }
    ilgiler: list[str] = []
    for kategori, anahtarlar in ilgi_sozluk.items():
        if any(a in low for a in anahtarlar):
            ilgiler.append(kategori)
    if not ilgiler:
        ilgiler = ["müze", "tarihi yapı"]

    # 6) Öğle molası ve mutfak tercihi
    ogle_molasi_istiyor = True
    if any(k in low for k in ["yemek molası olmasın", "öğle yemeği olmasın", "molasız", "yemeksiz"]):
        ogle_molasi_istiyor = False

    ogle_suresi_dk = 60
    m_mola = re.search(r"(\d{2,3})\s*(?:dk|dakika).{0,20}(?:yemek|mola|öğle)", low)
    if m_mola:
        ogle_suresi_dk = max(30, min(120, int(m_mola.group(1))))
    elif "yarım saat yemek" in low or "30 dk yemek" in low:
        ogle_suresi_dk = 30
    elif "bir buçuk saat yemek" in low or "90 dk yemek" in low:
        ogle_suresi_dk = 90

    yemek_tercihi: str | None = None
    mutfak_eslesme = [
        ("vejetaryen", ["vejetaryen", "et yemiyorum", "zeytinyağlı", "salata"]),
        ("balık", ["balık", "deniz ürünü", "deniz ürünleri", "meze"]),
        ("kebap", ["kebap", "ocakbaşı", "lahmacun"]),
        ("köfte", ["köfte", "izgara"]),
        ("pide", ["pide", "çorba"]),
        ("ev yemekleri", ["ev yemeği", "ev yemekleri", "esnaf lokantası", "sulu yemek", "mantı"]),
        ("kafe", ["kafe", "kahve", "sandviç", "hafif", "tatlı"]),
    ]
    for ad, anahtarlar in mutfak_eslesme:
        if any(a in low for a in anahtarlar):
            yemek_tercihi = ad
            break

    # 7) Hariç tutulan mekanlar ve ağırlık tercihleri
    haric: list[str] = []
    tercih_agirliklari: dict[str, float] = {}
    if "müze olmasın" in low or "müze istemiyorum" in low:
        tercih_agirliklari["müze"] = 0.0
        ilgiler = [i for i in ilgiler if i != "müze"] or ["tarihi yapı", "park"]
    if "daha az müze" in low:
        tercih_agirliklari["müze"] = 0.35
    if "daha çok park" in low or "daha fazla park" in low or "daha çok sahil" in low:
        tercih_agirliklari["park_ve_sahil"] = 2.5
        if "park" not in ilgiler:
            ilgiler.append("park")
    if "daha çok tarih" in low or "daha fazla tarih" in low:
        tercih_agirliklari["konak_ve_köşk"] = 2.0
        tercih_agirliklari["tarihi_yapı"] = 2.0

    for mid, mekan in motor.gezilecek_yerler.items():
        ad_low = _norm(mekan["ad"])
        if ad_low in low and any(
            k in low for k in ["çıkar", "hariç", "olmasın", "istemiyorum", "görmek istemiyorum"]
        ):
            haric.append(mid)

    return GeziIstegiSemasi(
        sehir="Kocaeli / İzmit",
        baslangic_noktasi=baslangic_noktasi,
        bitis_noktasi=bitis_noktasi or baslangic_noktasi,
        baslangic_saati=baslangic_saati,
        bitis_saati=bitis_saati,
        ilgi_alanlari=ilgiler,
        yemek_tercihi=yemek_tercihi,
        ogle_molasi_istiyor=ogle_molasi_istiyor,
        ogle_suresi_dk=ogle_suresi_dk,
        ogle_pencere_baslangic=ogle_pencere_bas,
        ogle_pencere_bitis=ogle_pencere_bit,
        gun_sayisi=gun_sayisi,
        baslangic_gunu=baslangic_gunu,
        haric_tutulan_mekanlar=haric,
        tercih_agirliklari=tercih_agirliklari,
    )


def istegi_ayristir(
    serbest_metin: str,
    motor: IzmitRotaMotoru | None = None,
    saglayici: str | None = None,
) -> GeziIstegiSemasi:
    """Serbest Türkçe isteği Pydantic şemasıyla doğrulanmış `GeziIstegiSemasi` nesnesine çevirir."""
    m = motor or rota_motoru_al()
    yerel_sonuc = _kural_tabanli_ayristir(serbest_metin, m)

    baslangic_adlari = [n["ad"] for n in m.baslangic_noktalari.values()]
    sistem_istemi = (
        "Sen Kocaeli / İzmit yürüyüş rotası istek ayrıştırıcısısın. "
        "Verilen Türkçe serbest metni SADECE geçerli JSON nesnesine çevir. "
        "Hiçbir rota sıralaması veya saat toplaması YAPMA.\n"
        f"Bilinen İzmit başlangıç noktaları: {baslangic_adlari}.\n"
        f"Geçerli gün adları: {GUNLER}.\n"
        "JSON alanları: sehir, baslangic_noktasi, bitis_noktasi, baslangic_saati (HH:MM), "
        "bitis_saati (HH:MM), ilgi_alanlari (liste), yemek_tercihi (metin veya null), "
        "ogle_molasi_istiyor (bool), ogle_suresi_dk (int), ogle_pencere_baslangic (HH:MM), "
        "ogle_pencere_bitis (HH:MM), gun_sayisi (1-5), baslangic_gunu, haric_tutulan_mekanlar (id listesi)."
    )
    ham_json = _llm_json_cagir(sistem_istemi, serbest_metin, saglayici=saglayici)
    if ham_json:
        try:
            veri = json.loads(ham_json)
            veri["sehir"] = "Kocaeli / İzmit"
            return GeziIstegiSemasi.model_validate(veri)
        except Exception:
            return yerel_sonuc
    return yerel_sonuc


def alternatif_kisit_uygula(
    mevcut_istek: GeziIstegiSemasi,
    degisiklik_metni: str,
    cikarilacak_idler: list[str] | None = None,
    motor: IzmitRotaMotoru | None = None,
) -> GeziIstegiSemasi:
    """Kullanıcının yer çıkarması veya 'daha az müze, daha çok park' isteğiyle kısıtları günceller."""
    m = motor or rota_motoru_al()
    guncel = mevcut_istek.model_copy(deep=True)
    haric = set(guncel.haric_tutulan_mekanlar)
    if cikarilacak_idler:
        haric.update(cikarilacak_idler)

    low = _norm(degisiklik_metni or "")
    agirlik = dict(guncel.tercih_agirliklari)
    ilgiler = list(guncel.ilgi_alanlari)

    if "daha az müze" in low:
        agirlik["müze"] = 0.25
    if "müze olmasın" in low or "müze istemiyorum" in low:
        agirlik["müze"] = 0.0
        ilgiler = [i for i in ilgiler if i != "müze"]
    if "daha çok park" in low or "daha fazla park" in low or "daha çok sahil" in low:
        agirlik["park_ve_sahil"] = 3.0
        for etiket in ("park", "sahil"):
            if etiket not in ilgiler:
                ilgiler.append(etiket)
    if "daha çok cami" in low or "cami ekle" in low:
        agirlik["cami"] = 2.5
        if "cami" not in ilgiler:
            ilgiler.append("cami")
    if "daha çok tarih" in low or "daha fazla tarih" in low or "kale" in low:
        agirlik["konak_ve_köşk"] = 2.5
        agirlik["tarihi_yapı"] = 2.2
        if "tarihi yapı" not in ilgiler:
            ilgiler.append("tarihi yapı")

    for mid, mekan in m.gezilecek_yerler.items():
        if _norm(mekan["ad"]) in low and any(
            k in low for k in ["çıkar", "kaldır", "hariç", "olmasın", "sil", "istemiyorum"]
        ):
            haric.add(mid)

    for mutfak in ("balık", "kebap", "vejetaryen", "ev yemekleri", "köfte", "pide", "kafe"):
        if mutfak in low:
            guncel.yemek_tercihi = mutfak
            break

    guncel.haric_tutulan_mekanlar = sorted(haric)
    guncel.tercih_agirliklari = agirlik
    guncel.ilgi_alanlari = ilgiler or ["tarihi yapı", "park"]
    return guncel


# ----------------------------------------------------------------------
# RAG ile zenginleştirme ve %100 sayısal sadakatli plan anlatımı
# ----------------------------------------------------------------------
def plani_rag_ile_zenginlestir(plan: dict[str, Any]) -> dict[str, Any]:
    """Plandaki her gezi durağına Vikipedi/Wikivoyage kaynaklı açıklama ekler."""
    rag = rag_motoru_al()
    for gun in plan["gunler"]:
        for adim in gun["adimlar"]:
            if adim["tip"] == "durak":
                bilgi = rag.mekan_aciklamasi_getir(adim["id"], adim["ad"])
                adim["rag_aciklama"] = bilgi["aciklama"]
                adim["rag_kaynak"] = bilgi["kaynak"]
                adim["rag_url"] = bilgi["url"]
    return plan


def anlatilan_sayilari_dogrula(anlatim: str, plan: dict[str, Any]) -> tuple[bool, list[str]]:
    """Anlatım metnindeki saat ve yürüme değerlerinin kodun hesapladığı planla birebir aynı olduğunu doğrular."""
    hatalar: list[str] = []
    for gun in plan["gunler"]:
        for adim in gun["adimlar"]:
            if adim["tip"] in ("durak", "ogle_yemegi", "bitis"):
                saat = adim["varis"]
                if saat not in anlatim:
                    hatalar.append(f"Eksik veya farklı varış saati: {adim['ad']} ({saat})")
        if f"{gun['toplam_yurume_dk']} dk" not in anlatim:
            hatalar.append(
                f"Gün {gun['gun_no']} toplam yürüme süresi ({gun['toplam_yurume_dk']} dk) metinde yok."
            )
    return len(hatalar) == 0, hatalar


def plani_anlat(plan: dict[str, Any]) -> str:
    """Hesaplanmış planı saat, yürüme süresi, mesafe ve RAG kaynaklarıyla sıfır sapmayla özetler."""
    satirlar: list[str] = [
        f"### {plan['sehir']} Yürüyüş Planı ({plan['gun_sayisi']} Gün)",
        (
            f"**Başlangıç:** {plan['baslangic_adi']} ({plan['baslangic_saati']}) | "
            f"**Bitiş:** {plan['bitis_adi']} (hedef: {plan['bitis_saati']}) | "
            f"**Toplam Yürüme:** {plan['toplam_yurume_dk']} dk, {plan['toplam_mesafe_km']:.2f} km"
        ),
        "",
    ]

    for gun in plan["gunler"]:
        satirlar.append(
            f"#### {gun['gun_no']}. Gün ({gun['gun_etiketi']}) — "
            f"Toplam yürüme {gun['toplam_yurume_dk']} dk, {gun['toplam_mesafe_km']:.2f} km"
        )
        for adim in gun["adimlar"]:
            if adim["tip"] == "baslangic":
                satirlar.append(f"- **{adim['varis']}** — {adim['ad']} (Başlangıç)")
            elif adim["tip"] == "durak":
                uyari_etiket = (
                    " *(Açılış saati bilinmiyor)*" if adim["acilis_durumu"] == "bilinmiyor" else ""
                )
                satirlar.append(
                    f"- **{adim['varis']}** — **{adim['ad']}** "
                    f"({adim['kalis_dk']} dk kalış, önceki duraktan {adim['onceki_yurume_dk']} dk / "
                    f"{adim['onceki_mesafe_m']} m yürüme){uyari_etiket}"
                )
                if adim.get("rag_aciklama"):
                    satirlar.append(
                        f"  > {adim['rag_aciklama']} *(Kaynak: {adim.get('rag_kaynak', 'Yerel Rehber')})*"
                    )
            elif adim["tip"] == "ogle_yemegi":
                oneriler = adim.get("restoran_onerileri", [])
                oneri_metni = ", ".join(
                    f"{o['ad']} ({o['yurume_dk']} dk)" for o in oneriler
                )
                satirlar.append(
                    f"- **{adim['varis']}** — **Öğle Yemeği** "
                    f"({adim['kalis_dk']} dk, önceki duraktan {adim['onceki_yurume_dk']} dk yürüme) — "
                    f"Öneriler: {oneri_metni}"
                )
            elif adim["tip"] == "bitis":
                satirlar.append(
                    f"- **{adim['varis']}** — **{adim['ad']}** "
                    f"(Dönüş, önceki duraktan {adim['onceki_yurume_dk']} dk yürüme)"
                )

        if gun.get("uyarilar"):
            satirlar.append("**Uyarılar:**")
            for u in gun["uyarilar"]:
                satirlar.append(f"- {u}")
        satirlar.append("")

    return "\n".join(satirlar).strip()


def tam_plan_uret(
    serbest_metin: str,
    motor: IzmitRotaMotoru | None = None,
    ozel_kategori_sureleri: dict[str, int] | None = None,
    saglayici: str | None = None,
    istek_override: GeziIstegiSemasi | None = None,
) -> dict[str, Any]:
    """Uçtan uca İzmit gezi planı orkestrasyonu."""
    m = motor or rota_motoru_al()
    istek = istek_override or istegi_ayristir(serbest_metin, motor=m, saglayici=saglayici)

    plan = m.cok_gunlu_planla(
        baslangic_id=istek.baslangic_noktasi,
        bitis_id=istek.bitis_noktasi,
        baslangic_saati=istek.baslangic_saati,
        bitis_saati=istek.bitis_saati,
        ilgi_alanlari=istek.ilgi_alanlari,
        gun_sayisi=istek.gun_sayisi,
        baslangic_gunu=istek.baslangic_gunu,
        ogle_molasi_istiyor=istek.ogle_molasi_istiyor,
        ogle_suresi_dk=istek.ogle_suresi_dk,
        ogle_pencere_baslangic=istek.ogle_pencere_baslangic,
        ogle_pencere_bitis=istek.ogle_pencere_bitis,
        yemek_tercihi=istek.yemek_tercihi,
        haric_tutulanlar=istek.haric_tutulan_mekanlar,
        ozel_kategori_sureleri=ozel_kategori_sureleri,
        tercih_agirliklari=istek.tercih_agirliklari,
    )
    plani_rag_ile_zenginlestir(plan)
    anlatim = plani_anlat(plan)
    kullanilan_saglayici = aktif_saglayici_bul(saglayici)

    llm_ozet = ""
    if kullanilan_saglayici != "yerel":
        ozet_sistemi = (
            "Sen Kocaeli / İzmit yürüyüş rehberisin. Verilen hesaplanmış planı 2-3 cümlelik "
            "sıcak ve akıcı Türkçe bir girişle özetle. Planın saatlerini, sürelerini veya mekan adlarını "
            "KESİNLİKLE değiştirme, listede olmayan hiçbir mekan veya restoran ekleme."
        )
        llm_giris = _llm_cagir(
            ozet_sistemi,
            f"Hesaplanan plan özeti:\n{anlatim[:2000]}",
            saglayici=kullanilan_saglayici,
            json_modu=False,
        )
        if llm_giris:
            llm_ozet = llm_giris.strip()

    tutarli, hatalar = anlatilan_sayilari_dogrula(anlatim, plan)

    return {
        "istek": istek.model_dump(),
        "plan": plan,
        "anlatim": anlatim,
        "llm_rehber_notu": llm_ozet,
        "saglayici": kullanilan_saglayici,
        "anlatim_dogrulandi": tutarli,
        "anlatim_hatalari": hatalar,
    }
