"""
Kocaeli (Gebze & Darıca) Rota Planlayıcı — Açık Kaynak MCP (Model Context Protocol) Araç Sunucusu.

Antigravity ve tüm MCP uyumlu açık kaynak ajanların deterministik Gebze & Darıca
rota motoruna, katalog mekan aramasına, restoran önerisine ve yerel RAG bilgi
tabanına standart MCP araçları üzerinden erişmesini sağlar.

Çalıştırma:
    python mcp_sunucu.py
"""

from __future__ import annotations

import json
from typing import Any

from llm_orkestrasyon import tam_plan_uret
from rag_motoru import rag_motoru_al
from rota_motoru import rota_motoru_al

try:
    from mcp.server.fastmcp import FastMCP

    MCP_MEVCUT = True
except Exception:
    MCP_MEVCUT = False


def mekan_ara_fn(ilgi_alanlari: list[str] | None = None, haric_tutulanlar: list[str] | None = None) -> dict[str, Any]:
    """Kocaeli (Gebze & Darıca) mekan kataloğundan ilgi alanlarına uygun gerçek mekanları döndürür."""
    motor = rota_motoru_al()
    mekanlar = motor.ilgi_alanina_gore_mekanlar(
        ilgi_alanlari=ilgi_alanlari,
        haric_tutulanlar=set(haric_tutulanlar or []),
    )
    return {
        "sehir": motor.veri["sehir"],
        "adet": len(mekanlar),
        "mekanlar": [
            {
                "id": m["id"],
                "ad": m["ad"],
                "kategori": m["kategori"],
                "kalis_dk": motor.kalis_suresi_getir(m),
                "acilis_notu": m.get("acilis_notu", "Açılış saati bilinmiyor"),
                "lat": m["lat"],
                "lon": m["lon"],
            }
            for m in mekanlar
        ],
    }


def yemek_yeri_ara_fn(
    referans_nokta_id: str,
    yemek_tercihi: str | None = None,
    maks_yurume_dk: int = 10,
) -> dict[str, Any]:
    """Belirtilen Gebze veya Darıca durağına en çok 10 dk yürüme mesafesindeki gerçek restoranları önerir."""
    motor = rota_motoru_al()
    nokta_id = motor.baslangic_noktasi_coz(referans_nokta_id)
    oneriler = motor.yemek_yeri_oner(
        referans_nokta_id=nokta_id,
        yemek_tercihi=yemek_tercihi,
        maks_yurume_dk=maks_yurume_dk,
        adet=3,
    )
    return {
        "referans_nokta_id": nokta_id,
        "maks_yurume_dk": maks_yurume_dk,
        "yemek_tercihi": yemek_tercihi,
        "oneriler": oneriler,
    }


def rag_mekan_acikla_fn(sorgu: str, top_k: int = 3) -> dict[str, Any]:
    """Gebze & Darıca Vikipedi ve Wikivoyage indeksinde arama yapıp kaynaklı açıklama döndürür."""
    rag = rag_motoru_al()
    sonuc = rag.kaynakli_yanit_uret(sorgu, top_k=top_k)
    sonuc["parcalar"] = rag.ara(sorgu, top_k=top_k)
    return sonuc


def rota_hesapla_fn(istek_metni: str) -> dict[str, Any]:
    """Serbest Türkçe Gebze & Darıca gezi isteğinden tam optimize edilmiş yürüyüş planı üretir."""
    return tam_plan_uret(istek_metni)


def gun_ortasi_planla_fn(
    mevcut_konum_id: str,
    mevcut_saat: str,
    bitis_id: str,
    bitis_saati: str,
    tamamlanan_idler: list[str],
    ilgi_alanlari: list[str] | None = None,
    gun: str = "carsamba",
    ogle_yapildi_mi: bool = False,
) -> dict[str, Any]:
    """Gün ortasında mevcut konum ve saatten kalan Gebze & Darıca rotasını yeniden hesaplar."""
    motor = rota_motoru_al()
    return motor.gun_ortasi_yeniden_planla(
        mevcut_konum_id=mevcut_konum_id,
        mevcut_saat=mevcut_saat,
        bitis_id=bitis_id,
        bitis_saati=bitis_saati,
        tamamlanan_idler=tamamlanan_idler,
        ilgi_alanlari=ilgi_alanlari,
        gun=gun,
        ogle_yapildi_mi=ogle_yapildi_mi,
    )


if MCP_MEVCUT:
    mcp = FastMCP("izmit-rota-planlayici")

    @mcp.tool()
    def mekan_ara(ilgi_alanlari: list[str] | None = None, haric_tutulanlar: list[str] | None = None) -> str:
        """Kocaeli (Gebze & Darıca) mekan kataloğunda ilgi alanına göre mekan arar."""
        return json.dumps(mekan_ara_fn(ilgi_alanlari, haric_tutulanlar), ensure_ascii=False, indent=2)

    @mcp.tool()
    def yemek_yeri_ara(
        referans_nokta_id: str,
        yemek_tercihi: str | None = None,
        maks_yurume_dk: int = 10,
    ) -> str:
        """Öğle molasına yakın (en çok 10 dk yürüme) Gebze & Darıca restoranlarını önerir."""
        return json.dumps(
            yemek_yeri_ara_fn(referans_nokta_id, yemek_tercihi, maks_yurume_dk),
            ensure_ascii=False,
            indent=2,
        )

    @mcp.tool()
    def rag_mekan_acikla(sorgu: str, top_k: int = 3) -> str:
        """Gebze & Darıca mekanları hakkında Vikipedi/Wikivoyage kaynaklı açıklama getirir."""
        return json.dumps(rag_mekan_acikla_fn(sorgu, top_k), ensure_ascii=False, indent=2)

    @mcp.tool()
    def rota_hesapla(istek_metni: str) -> str:
        """Serbest metin isteğinden deterministik en kısa Gebze & Darıca yürüyüş planını üretir."""
        return json.dumps(rota_hesapla_fn(istek_metni), ensure_ascii=False, indent=2)

    @mcp.tool()
    def gun_ortasi_yeniden_planla(
        mevcut_konum_id: str,
        mevcut_saat: str,
        bitis_id: str,
        bitis_saati: str,
        tamamlanan_idler: list[str],
        ilgi_alanlari: list[str] | None = None,
        gun: str = "carsamba",
        ogle_yapildi_mi: bool = False,
    ) -> str:
        """Tamamlanan yerleri çıkarıp mevcut konum ve saatten kalan günü yeniden planlar."""
        return json.dumps(
            gun_ortasi_planla_fn(
                mevcut_konum_id,
                mevcut_saat,
                bitis_id,
                bitis_saati,
                tamamlanan_idler,
                ilgi_alanlari,
                gun,
                ogle_yapildi_mi,
            ),
            ensure_ascii=False,
            indent=2,
        )


if __name__ == "__main__":
    if not MCP_MEVCUT:
        raise SystemExit("mcp paketi kurulu değil: python -m pip install mcp")
    mcp.run()
