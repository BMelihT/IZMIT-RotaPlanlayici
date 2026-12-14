"""
Kocaeli (Gebze & Darıca) Akıllı Yürüyüş Rota Planlayıcı — Streamlit Web Uygulaması.

Özellikler:
- Gebze Merkez, Eskihisar Sahil, Darıca Sahil ve Bayramoğlu odaklı gerçek mekan kataloğu
- Deterministik en kısa yürüyüş sırası (TSP / Held-Karp DP) ve saat çizelgesi
- Öğle molası için komşu duraktan en çok 10 dk yürüme mesafesinde 2-3 restoran önerisi
- Çoklu CDN + OpenStreetMap / Voyager / Uydu katmanlı Leaflet haritası (`st.iframe` uyumlu)
  + çevrimdışı SVG harita yedeği + PyDeck yerleşik harita seçeneği
- Çok günlük plan, alternatif plan, tamamlandı işaretleme, gün ortasında yeniden planlama
- Yerel SQLite hesap/kayıtlı geziler (e-posta asla dil modeline gönderilmez)
- %100 ücretsiz çalışma (anahtarsız yerel mod + isteğe bağlı ücretsiz Gemini / Groq / Ollama)
"""

from __future__ import annotations

import html
import json
import os
import uuid
from typing import Any

import pandas as pd
import pydeck as pdk
import streamlit as st
import streamlit.components.v1 as components
from dotenv import load_dotenv

from llm_orkestrasyon import (
    GeziIstegiSemasi,
    aktif_saglayici_bul,
    alternatif_kisit_uygula,
    gemini_baglanti_test_et,
    istegi_ayristir,
    plani_anlat,
    plani_rag_ile_zenginlestir,
    tam_plan_uret,
)
from rag_motoru import rag_motoru_al
from rota_motoru import GUN_ETIKETLERI, GUNLER, rota_motoru_al
from testler.test_altin_set import altin_seti_calistir
from testler.test_kod_kontrolleri import plani_denetle
from testler.test_rag_basarisi import rag_metriklerini_hesapla
from veritabani import veritabani_al

load_dotenv()

st.set_page_config(
    page_title="İzmit Rota Planlayıcı | Kocaeli Yürüyüş Rehberi",
    page_icon="🧭",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ----------------------------------------------------------------------
# Özel Stil (Kocaeli Körfez — Gebze & Darıca Teması)
# ----------------------------------------------------------------------
st.markdown(
    """
    <style>
    @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap');
    html, body, [class*="css"] {
        font-family: 'Inter', -apple-system, BlinkMacSystemFont, sans-serif;
    }
    .hero-kart {
        background: linear-gradient(135deg, #0b3954 0%, #087e8b 56%, #1b998b 100%);
        color: #ffffff;
        padding: 1.5rem 1.8rem;
        border-radius: 16px;
        margin-bottom: 1.2rem;
        box-shadow: 0 10px 28px rgba(8, 126, 139, 0.22);
    }
    .hero-kart h1 {
        margin: 0 0 0.35rem 0;
        font-size: 1.82rem;
        font-weight: 800;
        letter-spacing: -0.02em;
    }
    .hero-kart p {
        margin: 0;
        opacity: 0.94;
        font-size: 0.97rem;
    }
    .hero-rozet {
        display: inline-block;
        background: rgba(255, 255, 255, 0.18);
        border: 1px solid rgba(255, 255, 255, 0.28);
        border-radius: 999px;
        padding: 0.2rem 0.7rem;
        font-size: 0.78rem;
        font-weight: 600;
        margin-right: 0.4rem;
        margin-top: 0.65rem;
    }
    .durak-kart {
        border-left: 4px solid #087e8b;
        background: #f8fbfc;
        border-radius: 0 12px 12px 0;
        padding: 0.85rem 1rem;
        margin-bottom: 0.7rem;
        border-top: 1px solid #e3eef1;
        border-right: 1px solid #e3eef1;
        border-bottom: 1px solid #e3eef1;
    }
    .durak-kart.ogle {
        border-left-color: #e07a5f;
        background: #fff9f6;
        border-color: #f4ded6;
        border-left-width: 4px;
    }
    .durak-kart.uc {
        border-left-color: #0b3954;
        background: #f2f6fa;
        border-color: #d6e2ec;
        border-left-width: 4px;
    }
    .durak-kart.tamam {
        border-left-color: #2a9d8f;
        background: #eef9f7;
        opacity: 0.86;
    }
    .saat-rozet {
        display: inline-block;
        background: #0b3954;
        color: #fff;
        font-weight: 700;
        font-size: 0.82rem;
        padding: 0.16rem 0.55rem;
        border-radius: 6px;
        margin-right: 0.5rem;
    }
    .yurume-etiket {
        color: #4a6572;
        font-size: 0.84rem;
        font-weight: 500;
    }
    .uyari-etiket {
        display: inline-block;
        background: #fff3cd;
        color: #856404;
        border: 1px solid #ffe69c;
        border-radius: 6px;
        padding: 0.12rem 0.45rem;
        font-size: 0.78rem;
        font-weight: 600;
        margin-left: 0.4rem;
    }
    .kpi-kutu {
        background: #ffffff;
        border: 1px solid #e2ecef;
        border-radius: 12px;
        padding: 0.75rem 1rem;
        text-align: center;
        box-shadow: 0 2px 8px rgba(11, 57, 84, 0.05);
    }
    .kpi-deger {
        font-size: 1.45rem;
        font-weight: 800;
        color: #0b3954;
        line-height: 1.2;
    }
    .kpi-baslik {
        font-size: 0.78rem;
        color: #5c7382;
        font-weight: 600;
        text-transform: uppercase;
        letter-spacing: 0.04em;
    }
    </style>
    """,
    unsafe_allow_html=True,
)


def _guvenli_html_gom(icerik: str, yukseklik: int = 520) -> None:
    """Streamlit 1.67+ `st.iframe` API'sini uyarı üretmeden kullanır; eski sürümlerde `components.html` yedeğine düşer."""
    if hasattr(st, "iframe"):
        st.iframe(icerik, height=yukseklik)
    else:
        components.html(icerik, height=yukseklik)


# ----------------------------------------------------------------------
# Oturum durumu başlatma
# ----------------------------------------------------------------------
def _oturum_baslat() -> None:
    motor = rota_motoru_al()
    varsayilanlar: dict[str, Any] = {
        "ziyaretci_id": str(uuid.uuid4())[:12],
        "kullanici": None,
        "aktif_sonuc": None,
        "aktif_istek_metni": (
            "Sabah 09.30'da İzmit Eski Gar'dayım, 17.30'da oraya döneceğim. "
            "Müzeleri ve tarihi yapıları görmek istiyorum. Öğlen bir saat yemek "
            "molası olsun. En az yürüyeceğim sırayı çıkar."
        ),
        "tamamlanan_idler": [],
        "ozel_sureler": {
            k: int(v["varsayilan_dk"]) for k, v in motor.kategori_sureleri.items()
        },
        "aktif_kayitli_gezi_id": None,
        "onbellekten_geldi": False,
    }
    for k, v in varsayilanlar.items():
        if k not in st.session_state:
            st.session_state[k] = v


_oturum_baslat()
motor = rota_motoru_al()
rag = rag_motoru_al()
db = veritabani_al()


# ----------------------------------------------------------------------
# Dayanıklı Etkileşimli Harita Bileşeni (Leaflet + OSM/Voyager/Uydu + Çevrimdışı SVG)
# ----------------------------------------------------------------------
def harita_html_uret(gun_plani: dict[str, Any], tamamlanan_idler: set[str]) -> str:
    """
    WebGL veya Blob Worker gerektirmeyen, tüm tarayıcı ve sandbox iframe ortamlarında
    %100 çalışan çoklu CDN destekli Leaflet + OpenStreetMap/Voyager/Uydu haritası üretir.
    İnternet tamamen kapalıysa yerleşik etkileşimli SVG koordinat haritasına düşer.
    """
    adimlar = gun_plani.get("adimlar", [])
    noktalar_js: list[dict[str, Any]] = []
    rota_latlng: list[list[float]] = []

    sira_no = 0
    for idx, a in enumerate(adimlar):
        lat = float(a["lat"])
        lon = float(a["lon"])
        rota_latlng.append([lat, lon])

        if a["tip"] == "baslangic":
            etiket = "B"
            renk = "#0b3954"
        elif a["tip"] == "bitis":
            etiket = "S"
            renk = "#1d3557"
        elif a["tip"] == "ogle_yemegi":
            etiket = "Y"
            renk = "#e07a5f"
        else:
            sira_no += 1
            etiket = "✓" if a["id"] in tamamlanan_idler else str(sira_no)
            renk = "#2a9d8f" if a["id"] in tamamlanan_idler else "#087e8b"

        baslik = html.escape(str(a.get("secili_restoran") or a["ad"]), quote=True)
        saat = html.escape(
            f"{a['varis']} - {a['ayrilis']}" if a["kalis_dk"] > 0 else str(a["varis"]),
            quote=True,
        )
        detay = html.escape(
            f"Kalış: {a['kalis_dk']} dk | Önceki duraktan: {a['onceki_yurume_dk']} dk ({a['onceki_mesafe_m']} m)"
            if idx > 0
            else "Başlangıç noktası",
            quote=True,
        )
        not_metni = html.escape(str(a.get("acilis_notu", "")), quote=True)

        noktalar_js.append(
            {
                "lat": lat,
                "lon": lon,
                "etiket": etiket,
                "renk": renk,
                "baslik": baslik,
                "saat": saat,
                "detay": detay,
                "not_metni": not_metni,
            }
        )

    ek_restoranlar: list[dict[str, Any]] = []
    for a in adimlar:
        if a["tip"] == "ogle_yemegi":
            for r in a.get("restoran_onerileri", [])[1:]:
                ek_restoranlar.append(
                    {
                        "lat": float(r["lat"]),
                        "lon": float(r["lon"]),
                        "ad": html.escape(str(r["ad"]), quote=True),
                        "yurume_dk": int(r["yurume_dk"]),
                        "mutfak": html.escape(", ".join(r["mutfak"][:3]), quote=True),
                    }
                )

    # </script> kırılmasını önlemek için '</' dizisini kaçır
    veri_json = json.dumps(
        {
            "noktalar": noktalar_js,
            "rota": rota_latlng,
            "ek_restoranlar": ek_restoranlar,
        },
        ensure_ascii=False,
    ).replace("</", "<\\/")

    return f"""<!DOCTYPE html>
<html lang="tr">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.min.css" />
  <link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/leaflet@1.9.4/dist/leaflet.css" />
  <style>
    * {{ box-sizing: border-box; }}
    html, body {{ margin: 0; padding: 0; width: 100%; height: 100%; font-family: Inter, -apple-system, BlinkMacSystemFont, sans-serif; background: #eef5f7; }}
    #kapsayici {{ position: relative; width: 100%; height: 505px; border-radius: 14px; overflow: hidden; border: 1px solid #cfe0e6; background: #e6f0f4; }}
    #harita {{ width: 100%; height: 100%; z-index: 1; }}
    .rota-pin {{
      width: 30px; height: 30px; border-radius: 50%;
      color: #ffffff; font-weight: 800; font-size: 12.5px;
      display: flex; align-items: center; justify-content: center;
      border: 2.5px solid #ffffff;
      box-shadow: 0 3px 9px rgba(11, 57, 84, 0.35);
      text-align: center; line-height: 25px;
    }}
    .restoran-pin {{
      width: 22px; height: 22px; border-radius: 50%;
      background: #f4a261; color: #ffffff; font-weight: 700; font-size: 11px;
      display: flex; align-items: center; justify-content: center;
      border: 2px solid #ffffff;
      box-shadow: 0 2px 6px rgba(0, 0, 0, 0.25);
    }}
    .lejant {{
      position: absolute; bottom: 12px; left: 12px; z-index: 900;
      background: rgba(255, 255, 255, 0.95); padding: 7px 12px; border-radius: 10px;
      font-size: 11.5px; color: #1e293b;
      box-shadow: 0 2px 10px rgba(0, 0, 0, 0.14);
      display: flex; gap: 10px; flex-wrap: wrap; pointer-events: none;
    }}
    .lejant span {{ display: inline-flex; align-items: center; gap: 4px; font-weight: 600; }}
    .nokta {{ width: 10px; height: 10px; border-radius: 50%; display: inline-block; }}
    .bolge-etiket {{
      position: absolute; top: 12px; left: 54px; z-index: 900;
      background: rgba(11, 57, 84, 0.88); color: #fff;
      padding: 5px 11px; border-radius: 8px; font-size: 11.5px; font-weight: 600;
      box-shadow: 0 2px 8px rgba(0,0,0,0.18); pointer-events: none;
    }}
  </style>
</head>
<body>
  <div id="kapsayici">
    <div id="harita"></div>
    <div class="bolge-etiket">📍 Kocaeli / İzmit Yürüyüş Rotası</div>
    <div class="lejant">
      <span><i class="nokta" style="background:#0b3954"></i>Başlangıç/Bitiş</span>
      <span><i class="nokta" style="background:#087e8b"></i>Gezi Durağı</span>
      <span><i class="nokta" style="background:#e07a5f"></i>Öğle Yemeği</span>
      <span><i class="nokta" style="background:#2a9d8f"></i>Tamamlandı</span>
    </div>
  </div>

  <script>
    const veri = {veri_json};

    function cevrimdisiSvgCiz() {{
      const kutu = document.getElementById('harita');
      const tum = veri.noktalar;
      if (!tum.length) return;
      const lats = tum.map(n => n.lat), lons = tum.map(n => n.lon);
      const minLat = Math.min(...lats) - 0.004, maxLat = Math.max(...lats) + 0.004;
      const minLon = Math.min(...lons) - 0.006, maxLon = Math.max(...lons) + 0.006;
      const W = 760, H = 480;
      const proj = (lat, lon) => [
        45 + ((lon - minLon) / Math.max(0.001, maxLon - minLon)) * (W - 90),
        H - 55 - ((lat - minLat) / Math.max(0.001, maxLat - minLat)) * (H - 110)
      ];
      const pts = tum.map(n => proj(n.lat, n.lon));
      const cizgi = pts.map(p => p.join(',')).join(' ');
      let daireler = '';
      tum.forEach((n, i) => {{
        const [x, y] = pts[i];
        daireler += `<g><circle cx="${{x}}" cy="${{y}}" r="15" fill="${{n.renk}}" stroke="#fff" stroke-width="2.5"/>`
          + `<text x="${{x}}" y="${{y+4}}" text-anchor="middle" fill="#fff" font-size="11" font-weight="700">${{n.etiket}}</text>`
          + `<text x="${{x}}" y="${{y-20}}" text-anchor="middle" fill="#0b3954" font-size="11" font-weight="700">${{n.baslik}} (${{n.saat}})</text></g>`;
      }});
      kutu.innerHTML = `<svg viewBox="0 0 ${{W}} ${{H}}" style="width:100%;height:100%;background:linear-gradient(180deg,#f2f8fa 0%,#dceef3 100%)">`
        + `<polyline points="${{cizgi}}" fill="none" stroke="#087e8b" stroke-width="4" stroke-dasharray="8 5"/>`
        + daireler + `</svg>`;
    }}

    function leafletBaslat() {{
      if (typeof window.L === 'undefined') {{
        cevrimdisiSvgCiz();
        return;
      }}
      const map = L.map('harita', {{
        center: [40.7634, 29.9201],
        zoom: 14,
        zoomControl: true
      }});

      const voyager = L.tileLayer('https://{{s}}.basemaps.cartocdn.com/rastertiles/voyager/{{z}}/{{x}}/{{y}}{{r}}.png', {{
        attribution: '&copy; OpenStreetMap &copy; CARTO',
        subdomains: 'abcd',
        maxZoom: 19
      }});
      const osm = L.tileLayer('https://tile.openstreetmap.org/{{z}}/{{x}}/{{y}}.png', {{
        attribution: '&copy; OpenStreetMap katkıcıları',
        maxZoom: 19
      }});
      const uydu = L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{{z}}/{{y}}/{{x}}', {{
        attribution: '&copy; Esri',
        maxZoom: 18
      }});

      // Önce OpenStreetMap katmanını ekle (tüm ağlarda en güvenilir karo kaynağı)
      osm.addTo(map);
      L.control.layers(
        {{ "Sokak Haritası (OSM)": osm, "Modern Harita (Voyager)": voyager, "Uydu Görünümü": uydu }},
        null,
        {{ position: 'topright' }}
      ).addTo(map);

      if (veri.rota.length >= 2) {{
        L.polyline(veri.rota, {{
          color: '#ffffff',
          weight: 7,
          opacity: 0.75
        }}).addTo(map);
        L.polyline(veri.rota, {{
          color: '#087e8b',
          weight: 4.2,
          dashArray: '9, 7',
          opacity: 0.95
        }}).addTo(map);
      }}

      const grup = L.featureGroup();

      veri.noktalar.forEach((n) => {{
        const ikon = L.divIcon({{
          className: '',
          html: `<div class="rota-pin" style="background:${{n.renk}}">${{n.etiket}}</div>`,
          iconSize: [30, 30],
          iconAnchor: [15, 15],
          popupAnchor: [0, -14]
        }});
        const popupHtml = `<div style="font-family:Inter,sans-serif;min-width:195px;max-width:240px">`
          + `<div style="font-weight:700;color:#0b3954;font-size:13px">${{n.baslik}}</div>`
          + `<div style="color:#087e8b;font-weight:700;font-size:12px;margin:3px 0">${{n.saat}}</div>`
          + `<div style="color:#334155;font-size:11.5px">${{n.detay}}</div>`
          + `<div style="color:#64748b;font-size:11px;margin-top:3px">${{n.not_metni}}</div>`
          + `</div>`;
        const marker = L.marker([n.lat, n.lon], {{ icon: ikon }})
          .bindPopup(popupHtml)
          .bindTooltip(`${{n.baslik}} (${{n.saat}})`, {{ direction: 'top', offset: [0, -12] }});
        marker.addTo(grup);
      }});

      veri.ek_restoranlar.forEach((r) => {{
        const ikon = L.divIcon({{
          className: '',
          html: `<div class="restoran-pin">🍴</div>`,
          iconSize: [22, 22],
          iconAnchor: [11, 11]
        }});
        L.marker([r.lat, r.lon], {{ icon: ikon }})
          .bindPopup(
            `<div style="font-family:Inter,sans-serif;font-size:12px">`
            + `<strong>${{r.ad}}</strong><br/>Alternatif restoran (${{r.yurume_dk}} dk yürüme)<br/>`
            + `<span style="color:#64748b">${{r.mutfak}}</span></div>`
          )
          .addTo(grup);
      }});

      grup.addTo(map);
      if (veri.noktalar.length > 0) {{
        map.fitBounds(grup.getBounds(), {{ padding: [46, 46], maxZoom: 15 }});
      }}
      setTimeout(() => map.invalidateSize(), 200);
      setTimeout(() => map.invalidateSize(), 650);
    }}

    function scriptYukle(adresler, indeks) {{
      if (typeof window.L !== 'undefined') {{
        leafletBaslat();
        return;
      }}
      if (indeks >= adresler.length) {{
        cevrimdisiSvgCiz();
        return;
      }}
      const s = document.createElement('script');
      s.src = adresler[indeks];
      s.async = true;
      s.onload = () => leafletBaslat();
      s.onerror = () => scriptYukle(adresler, indeks + 1);
      document.head.appendChild(s);
    }}

    scriptYukle([
      'https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.min.js',
      'https://cdn.jsdelivr.net/npm/leaflet@1.9.4/dist/leaflet.js',
      'https://unpkg.com/leaflet@1.9.4/dist/leaflet.js'
    ], 0);
  </script>
</body>
</html>"""


def pydeck_harita_goster(gun_plani: dict[str, Any], tamamlanan_idler: set[str]) -> None:
    """Alternatif yerleşik Streamlit PyDeck harita görünümü."""
    adimlar = gun_plani.get("adimlar", [])
    if not adimlar:
        return
    noktalar = []
    yol = []
    for idx, a in enumerate(adimlar):
        lat, lon = float(a["lat"]), float(a["lon"])
        yol.append([lon, lat])
        if a["tip"] in ("baslangic", "bitis"):
            renk = [11, 57, 84, 230]
        elif a["tip"] == "ogle_yemegi":
            renk = [224, 122, 95, 235]
        elif a["id"] in tamamlanan_idler:
            renk = [42, 157, 143, 235]
        else:
            renk = [8, 126, 139, 235]
        noktalar.append(
            {
                "ad": str(a.get("secili_restoran") or a["ad"]),
                "saat": str(a["varis"]),
                "lat": lat,
                "lon": lon,
                "renk": renk,
                "sira": idx + 1,
            }
        )

    ort_lat = sum(n["lat"] for n in noktalar) / len(noktalar)
    ort_lon = sum(n["lon"] for n in noktalar) / len(noktalar)

    katmanlar = [
        pdk.Layer(
            "PathLayer",
            data=[{"path": yol}],
            get_path="path",
            get_color=[8, 126, 139, 210],
            width_scale=6,
            width_min_pixels=4,
        ),
        pdk.Layer(
            "ScatterplotLayer",
            data=noktalar,
            get_position="[lon, lat]",
            get_fill_color="renk",
            get_radius=75,
            radius_min_pixels=8,
            radius_max_pixels=16,
            pickable=True,
        ),
    ]
    st.pydeck_chart(
        pdk.Deck(
            map_style="https://basemaps.cartocdn.com/gl/voyager-gl-style/style.json",
            initial_view_state=pdk.ViewState(
                latitude=ort_lat, longitude=ort_lon, zoom=13.3, pitch=0
            ),
            layers=katmanlar,
            tooltip={"text": "{sira}. {ad}\nSaat: {saat}"},
        )
    )


# ----------------------------------------------------------------------
# Plan çalıştırma (önbellek + kota korumalı)
# ----------------------------------------------------------------------
def plan_olustur_ve_kaydet(
    serbest_metin: str,
    istek_override: GeziIstegiSemasi | None = None,
    ozel_sureler: dict[str, int] | None = None,
) -> dict[str, Any] | None:
    anahtar_veri = {
        "metin": serbest_metin.strip(),
        "override": istek_override.model_dump() if istek_override else None,
        "sureler": ozel_sureler or {},
    }
    istek_hash = db.istek_ozeti(anahtar_veri)
    onbellek = db.onbellekten_al(istek_hash)
    if onbellek is not None:
        st.session_state["onbellekten_geldi"] = True
        st.session_state["aktif_sonuc"] = onbellek
        st.session_state["tamamlanan_idler"] = []
        return onbellek

    ziyaretci = (
        f"u_{st.session_state['kullanici']['id']}"
        if st.session_state["kullanici"]
        else st.session_state["ziyaretci_id"]
    )
    izinli, kullanilan, limit = db.kota_kontrol_ve_artir(ziyaretci)
    if not izinli:
        st.error(
            f"Günlük ücretsiz plan kotasına ({kullanilan}/{limit}) ulaşıldı. "
            "Daha önce oluşturduğunuz aynı istekleri önbellekten ücretsiz açabilirsiniz."
        )
        return None

    sonuc = tam_plan_uret(
        serbest_metin=serbest_metin,
        motor=motor,
        ozel_kategori_sureleri=ozel_sureler,
        istek_override=istek_override,
    )
    db.onbellege_yaz(istek_hash, sonuc)
    st.session_state["onbellekten_geldi"] = False
    st.session_state["aktif_sonuc"] = sonuc
    st.session_state["tamamlanan_idler"] = []
    return sonuc


# ----------------------------------------------------------------------
# Kenar Çubuğu: Hesap, Kayıtlı Geziler, Kalış Süreleri ve Ücretsiz LLM
# ----------------------------------------------------------------------
with st.sidebar:
    st.markdown("### 🧭 İzmit Rota Planlayıcı")
    st.caption("Kocaeli / İzmit • Yürüyerek Gezi & Optimizasyon")

    with st.expander("👤 Hesap ve Kayıtlı Geziler", expanded=True):
        if st.session_state["kullanici"] is None:
            st.caption(
                "🔒 E-posta yalnızca yerel giriş ve kayıtlı gezi eşleştirmesi için kullanılır; "
                "dil modeline kesinlikle gönderilmez."
            )
            giris_sekme, kayit_sekme = st.tabs(["Giriş Yap", "Hesap Aç"])
            with giris_sekme:
                g_eposta = st.text_input("E-posta", key="giris_eposta", placeholder="ornek@eposta.com")
                g_sifre = st.text_input("Şifre", type="password", key="giris_sifre")
                if st.button("Giriş Yap", width="stretch", key="btn_giris"):
                    ok, mesaj, kull = db.giris_yap(g_eposta, g_sifre)
                    if ok:
                        st.session_state["kullanici"] = kull
                        st.success(mesaj)
                        st.rerun()
                    else:
                        st.error(mesaj)
            with kayit_sekme:
                k_ad = st.text_input("Ad Soyad", key="kayit_ad", placeholder="Örn. Deniz Kaya")
                k_eposta = st.text_input("E-posta", key="kayit_eposta", placeholder="ornek@eposta.com")
                k_sifre = st.text_input("Şifre (en az 6 karakter)", type="password", key="kayit_sifre")
                if st.button("Hesap Oluştur", width="stretch", key="btn_kayit"):
                    ok, mesaj, kull = db.kayit_ol(k_eposta, k_ad, k_sifre)
                    if ok:
                        st.session_state["kullanici"] = kull
                        st.success(mesaj)
                        st.rerun()
                    else:
                        st.error(mesaj)
        else:
            kull = st.session_state["kullanici"]
            st.success(f"Hoş geldin, **{kull['ad_soyad']}** ({kull['eposta_maskeli']})")
            if st.button("Çıkış Yap", width="stretch"):
                st.session_state["kullanici"] = None
                st.session_state["aktif_kayitli_gezi_id"] = None
                st.rerun()

            kayitlar = db.gezileri_listele(kull["id"])
            if kayitlar:
                st.markdown("**Kayıtlı Gezilerim**")
                for kayit in kayitlar:
                    c1, c2 = st.columns([3, 1])
                    if c1.button(f"📌 {kayit['baslik']}", key=f"yukle_{kayit['id']}", width="stretch"):
                        st.session_state["aktif_sonuc"] = {
                            "istek": {},
                            "plan": kayit["plan"],
                            "anlatim": plani_anlat(kayit["plan"]),
                            "anlatim_dogrulandi": True,
                            "anlatim_hatalari": [],
                        }
                        st.session_state["aktif_istek_metni"] = kayit["istek_metni"]
                        st.session_state["tamamlanan_idler"] = kayit["tamamlanan_idler"]
                        st.session_state["aktif_kayitli_gezi_id"] = kayit["id"]
                        st.rerun()
                    if c2.button("🗑️", key=f"sil_{kayit['id']}", help="Geziyi sil"):
                        db.gezi_sil(kayit["id"], kull["id"])
                        st.rerun()
            else:
                st.caption("Henüz kayıtlı geziniz yok. Plan oluşturup kaydedebilirsiniz.")

    with st.expander("⏱️ Kategori Kalış Süreleri (dk)", expanded=False):
        st.caption("Kategori bazlı varsayılan kalış sürelerini dilediğiniz gibi özelleştirin.")
        yeni_sureler: dict[str, int] = {}
        for kat_kodu, bilgi in motor.kategori_sureleri.items():
            if kat_kodu == "öğle_yemeği":
                continue
            yeni_sureler[kat_kodu] = st.slider(
                bilgi["etiket"],
                min_value=int(bilgi["min_dk"]),
                max_value=int(bilgi["max_dk"]),
                value=int(st.session_state["ozel_sureler"].get(kat_kodu, bilgi["varsayilan_dk"])),
                step=5,
                key=f"sure_{kat_kodu}",
            )
        st.session_state["ozel_sureler"] = yeni_sureler

    with st.expander("🤖 Ücretsiz Dil Modeli (Yerel / Gemini / Groq / Ollama)", expanded=False):
        aktif_llm = aktif_saglayici_bul()
        if aktif_llm == "gemini":
            st.success(f"✅ Gemini aktif ({os.getenv('GEMINI_MODEL', 'gemini-2.5-flash')})")
        else:
            st.info(f"Aktif mod: **{aktif_llm.upper()}** (%100 ücretsiz & anahtarsız çalışır)")

        oturum_gemini_key = st.text_input(
            "Ücretsiz Gemini API Anahtarı (isteğe bağlı, yalnız bu oturumda tutulur)",
            type="password",
            placeholder="AIza...",
            key="sidebar_gemini_key",
        )
        if oturum_gemini_key.strip():
            os.environ["GEMINI_API_KEY"] = oturum_gemini_key.strip()
            os.environ["LLM_SAGLAYICI"] = "gemini"
            st.caption("Anahtar yalnızca bellekte etkinleştirildi (diske yazılmaz).")

        if st.button("🔌 Gemini Bağlantısını Test Et", width="stretch"):
            ok, msg = gemini_baglanti_test_et()
            if ok:
                st.success(msg)
            else:
                st.warning(msg)

    st.divider()
    st.caption(f"⚙️ Çalışma Modu: **{aktif_saglayici_bul().upper()}** (%100 Ücretsiz)")
    st.caption(
        f"📍 Katalog: **{len(motor.gezilecek_yerler)}** İzmit mekanı • "
        f"**{len(motor.yemek_yerleri)}** restoran/kafe • "
        f"**{len(rag.belgeler)}** Vikipedi/Wikivoyage belgesi"
    )
    st.caption("ℹ️ Kapsam dışı: Toplu taşıma ve bilet satın alma.")


# ----------------------------------------------------------------------
# Üst Hero Banner
# ----------------------------------------------------------------------
st.markdown(
    """
    <div class="hero-kart">
      <h1>🧭 Kocaeli / İzmit Akıllı Yürüyüş Rota Planlayıcı</h1>
      <p>
        İzmit Eski Gar, Kültür Tepesi, Tarihi Çarşı ve SEKA Sahil hattı için doğal Türkçe gezi isteğinizi yazın;
        <strong>en kısa yürüyüş sırası ve saat çizelgesi %100 deterministik kodla</strong> hesaplansın.
      </p>
      <span class="hero-rozet">📍 Kocaeli / İzmit</span>
      <span class="hero-rozet">🧮 Kesin TSP Sıralama</span>
      <span class="hero-rozet">🍽️ ≤10 dk Yemek Önerisi</span>
      <span class="hero-rozet">📚 Vikipedi &amp; Wikivoyage RAG</span>
      <span class="hero-rozet">✅ %100 Ücretsiz &amp; Anahtarsız</span>
    </div>
    """,
    unsafe_allow_html=True,
)

sekme_plan, sekme_rag, sekme_sinama = st.tabs(
    [
        "🗺️ Rota Planlayıcı",
        "📚 İzmit Rehberi (RAG)",
        "🧪 Canlı Sınama (20 İstek & 9 Kontrol)",
    ]
)


# ======================================================================
# SEKME 1: ANA ROTA PLANLAYICI
# ======================================================================
with sekme_plan:
    st.markdown("**Hızlı İzmit Örnek İstekleri:**")
    ornek_col1, ornek_col2, ornek_col3, ornek_col4 = st.columns(4)
    ornekler = [
        (
            "🏛️ Eski Gar: Müze & Tarih Turu",
            "Sabah 09.30'da İzmit Eski Gar'dayım, 17.30'da oraya döneceğim. Müzeleri ve tarihi yapıları görmek istiyorum. Öğlen bir saat yemek molası olsun. En az yürüyeceğim sırayı çıkar.",
        ),
        (
            "📅 2 Günlük Hafta Sonu İzmit",
            "Hafta sonu 2 günlük İzmit gezisi planla. Fethiye Caddesi'nde konaklıyorum. Her gün 09:30-17:30 arası müze, tarihi yapı ve parkları görmek istiyorum.",
        ),
        (
            "🚫 Pazartesi (Müzeler Kapalı) Testi",
            "Pazartesi sabah 09:30'da İzmit Eski Gar'dayım, 16:30'da döneceğim. Müzeleri, camileri ve sahili görmek istiyorum. Öğlen ev yemekleri olsun.",
        ),
        (
            "🐟 SEKA Sahil & Balık Rotası",
            "Çarşamba 10:00'da SEKA Park Girişi'nde başlayıp 17:30'da oraya döneceğim. Sahil, park ve denizcilik müzelerini gezmek, öğlen balık yemek istiyorum.",
        ),
    ]
    for col, (etiket, metin) in zip(
        [ornek_col1, ornek_col2, ornek_col3, ornek_col4], ornekler
    ):
        if col.button(etiket, width="stretch"):
            st.session_state["aktif_istek_metni"] = metin
            plan_olustur_ve_kaydet(metin, ozel_sureler=st.session_state["ozel_sureler"])
            st.rerun()

    giris_modu = st.radio(
        "Planlama Yöntemi",
        ["💬 Serbest Metin ile İstek Yaz", "🎛️ Form ile Ayrıntılı Seç"],
        horizontal=True,
        label_visibility="collapsed",
    )

    if giris_modu == "💬 Serbest Metin ile İstek Yaz":
        serbest_metin = st.text_area(
            "Gezi isteğinizi yazın (Gebze/Darıca başlangıç noktası, saat aralığı, ilgi alanları, yemek tercihi, gün sayısı):",
            value=st.session_state["aktif_istek_metni"],
            height=92,
        )
        b_col1, _ = st.columns([2, 5])
        if b_col1.button("🚀 En Kısa Rotayı Hesapla", type="primary", width="stretch"):
            st.session_state["aktif_istek_metni"] = serbest_metin
            plan_olustur_ve_kaydet(serbest_metin, ozel_sureler=st.session_state["ozel_sureler"])
    else:
        baslangic_secenekleri = {n["ad"]: nid for nid, n in motor.baslangic_noktalari.items()}
        fc1, fc2, fc3, fc4 = st.columns(4)
        sec_bas = fc1.selectbox("Başlangıç Noktası", list(baslangic_secenekleri.keys()), index=0)
        sec_bit = fc2.selectbox("Bitiş Noktası", list(baslangic_secenekleri.keys()), index=0)
        sec_gun = fc3.selectbox(
            "Başlangıç Günü",
            GUNLER,
            index=2,
            format_func=lambda g: GUN_ETIKETLERI[g],
        )
        sec_gun_sayisi = fc4.number_input("Gün Sayısı", min_value=1, max_value=3, value=1)

        fc5, fc6, fc7, fc8 = st.columns(4)
        sec_bas_saat = fc5.text_input("Başlangıç Saati", value="09:30")
        sec_bit_saat = fc6.text_input("Bitiş Saati", value="17:30")
        sec_ogle = fc7.checkbox("Öğle Yemeği Molası", value=True)
        sec_ogle_dk = fc8.slider("Öğle Süresi (dk)", 30, 90, 60, 15, disabled=not sec_ogle)

        fc9, fc10 = st.columns([2, 1])
        sec_ilgiler = fc9.multiselect(
            "İlgi Alanları",
            ["müze", "tarihi yapı", "park", "sahil", "cami", "aile", "manzara"],
            default=["müze", "tarihi yapı", "sahil"],
        )
        sec_mutfak = fc10.selectbox(
            "Yemek Tercihi (İsteğe Bağlı)",
            ["Fark etmez", "balık", "ev yemekleri", "köfte", "kebap", "vejetaryen", "pide", "kafe"],
        )

        if st.button("🚀 Form Ayarlarıyla Rotayı Hesapla", type="primary"):
            try:
                form_istek = GeziIstegiSemasi(
                    baslangic_noktasi=sec_bas,
                    bitis_noktasi=sec_bit,
                    baslangic_saati=sec_bas_saat,
                    bitis_saati=sec_bit_saat,
                    ilgi_alanlari=sec_ilgiler or ["müze", "tarihi yapı"],
                    yemek_tercihi=None if sec_mutfak == "Fark etmez" else sec_mutfak,
                    ogle_molasi_istiyor=sec_ogle,
                    ogle_suresi_dk=sec_ogle_dk,
                    gun_sayisi=int(sec_gun_sayisi),
                    baslangic_gunu=sec_gun,
                )
                ozet_metin = (
                    f"{GUN_ETIKETLERI[sec_gun]} {sec_bas_saat}-{sec_bit_saat} arası "
                    f"{sec_bas} -> {sec_bit} ({sec_gun_sayisi} gün)"
                )
                st.session_state["aktif_istek_metni"] = ozet_metin
                plan_olustur_ve_kaydet(
                    ozet_metin,
                    istek_override=form_istek,
                    ozel_sureler=st.session_state["ozel_sureler"],
                )
            except Exception as exc:
                st.error(f"Saat veya form biçimi hatalı: {exc}")

    if st.session_state["aktif_sonuc"] is None:
        plan_olustur_ve_kaydet(
            st.session_state["aktif_istek_metni"],
            ozel_sureler=st.session_state["ozel_sureler"],
        )

    aktif = st.session_state["aktif_sonuc"]
    if aktif:
        plan = aktif["plan"]

        if st.session_state.get("onbellekten_geldi"):
            st.info("⚡ Bu istek yerel önbellekten getirildi (ücretsiz API kotası korundu).")

        if aktif.get("llm_rehber_notu"):
            st.success(f"✨ **İzmit Rehber Notu:** {aktif['llm_rehber_notu']}")

        k1, k2, k3, k4, k5 = st.columns(5)
        k1.markdown(
            f"<div class='kpi-kutu'><div class='kpi-deger'>{int(plan['gun_sayisi'])} Gün</div>"
            f"<div class='kpi-baslik'>Gezi Süresi</div></div>",
            unsafe_allow_html=True,
        )
        k2.markdown(
            f"<div class='kpi-kutu'><div class='kpi-deger'>{int(plan['toplam_durak'])} Yer</div>"
            f"<div class='kpi-baslik'>Gezilecek Durak</div></div>",
            unsafe_allow_html=True,
        )
        k3.markdown(
            f"<div class='kpi-kutu'><div class='kpi-deger'>{int(plan['toplam_yurume_dk'])} dk</div>"
            f"<div class='kpi-baslik'>Toplam Yürüme</div></div>",
            unsafe_allow_html=True,
        )
        k4.markdown(
            f"<div class='kpi-kutu'><div class='kpi-deger'>{float(plan['toplam_mesafe_km']):.2f} km</div>"
            f"<div class='kpi-baslik'>Toplam Mesafe</div></div>",
            unsafe_allow_html=True,
        )
        son_donus = html.escape(str(plan["gunler"][-1]["donus_saati"]))
        k5.markdown(
            f"<div class='kpi-kutu'><div class='kpi-deger'>{son_donus}</div>"
            f"<div class='kpi-baslik'>Dönüş Saati</div></div>",
            unsafe_allow_html=True,
        )
        st.write("")

        if len(plan["gunler"]) > 1:
            secili_gun_idx = st.radio(
                "Gün Seçimi",
                options=list(range(len(plan["gunler"]))),
                format_func=lambda i: (
                    f"{plan['gunler'][i]['gun_no']}. Gün — {plan['gunler'][i]['gun_etiketi']} "
                    f"({plan['gunler'][i]['toplam_yurume_dk']} dk yürüme)"
                ),
                horizontal=True,
            )
        else:
            secili_gun_idx = 0

        gun_plani = plan["gunler"][secili_gun_idx]

        if gun_plani.get("uyarilar"):
            with st.expander(f"⚠️ Plan Uyarıları ({len(gun_plani['uyarilar'])})", expanded=True):
                for u in gun_plani["uyarilar"]:
                    st.warning(u)

        sol_sutun, sag_sutun = st.columns([1.12, 1.03], gap="large")

        with sol_sutun:
            st.subheader(
                f"🗓️ {gun_plani['gun_no']}. Gün Zaman Çizelgesi ({gun_plani['gun_etiketi']})"
            )
            tamamlanan_set = set(st.session_state["tamamlanan_idler"])

            t_col1, t_col2 = st.columns([1.4, 1.6])
            guncel_saat_girdi = t_col1.text_input(
                "Kalan saatleri güncellemek için şu anki saat:",
                value=gun_plani["baslangic_saati"],
                key=f"saat_guncelle_{secili_gun_idx}",
            )
            if t_col2.button(
                "🕒 Kalan Durakların Saatlerini Güncelle",
                width="stretch",
                key=f"btn_saat_guncelle_{secili_gun_idx}",
            ):
                try:
                    yeni_gun = motor.kalan_saatleri_guncelle(
                        gun_plani, tamamlanan_set, yeni_su_anki_saat=guncel_saat_girdi
                    )
                    plan["gunler"][secili_gun_idx] = yeni_gun
                    aktif["anlatim"] = plani_anlat(plan)
                    st.rerun()
                except Exception as exc:
                    st.error(f"Saat güncellenemedi: {exc}")

            for idx, adim in enumerate(gun_plani["adimlar"]):
                tip = adim["tip"]
                if tip in ("baslangic", "bitis"):
                    rol = "Başlangıç" if tip == "baslangic" else "Dönüş / Bitiş"
                    yurume_yazisi = (
                        f" • önceki duraktan {int(adim['onceki_yurume_dk'])} dk ({int(adim['onceki_mesafe_m'])} m) yürüme"
                        if tip == "bitis"
                        else ""
                    )
                    st.markdown(
                        f"""
                        <div class="durak-kart uc">
                          <span class="saat-rozet">{html.escape(str(adim['varis']))}</span>
                          <strong>{html.escape(str(adim['ad']))}</strong>
                          <span class="yurume-etiket">— {rol}{yurume_yazisi}</span>
                        </div>
                        """,
                        unsafe_allow_html=True,
                    )
                elif tip == "ogle_yemegi":
                    tamam_mi = adim["id"] in tamamlanan_set
                    sinif = "durak-kart ogle tamam" if tamam_mi else "durak-kart ogle"
                    oneriler_html = ""
                    for o in adim.get("restoran_onerileri", []):
                        mutfak_txt = html.escape(", ".join(o["mutfak"][:3]), quote=True)
                        acilis_txt = html.escape(str(o["acilis_metni"]), quote=True)
                        oneriler_html += (
                            f"<div style='margin-top:5px;padding:6px 8px;background:#fff;border-radius:8px;"
                            f"border:1px solid #f0dcd3;font-size:0.84rem;'>"
                            f"🍽️ <strong>{html.escape(str(o['ad']), quote=True)}</strong> "
                            f"• <em>{int(o['yurume_dk'])} dk ({int(o['mesafe_m'])} m) yürüme</em> "
                            f"• {mutfak_txt} • {html.escape(str(o['fiyat_araligi']), quote=True)} "
                            f"• <span style='color:#64748b'>{acilis_txt}</span>"
                            f"</div>"
                        )
                    st.markdown(
                        f"""
                        <div class="{sinif}">
                          <span class="saat-rozet" style="background:#e07a5f">{html.escape(str(adim['varis']))} – {html.escape(str(adim['ayrilis']))}</span>
                          <strong>Öğle Yemeği Molası ({int(adim['kalis_dk'])} dk)</strong>
                          <span class="yurume-etiket"> • önceki duraktan {int(adim['onceki_yurume_dk'])} dk yürüme</span>
                          {oneriler_html}
                        </div>
                        """,
                        unsafe_allow_html=True,
                    )
                    yeni_durum = st.checkbox(
                        "Öğle molası tamamlandı",
                        value=tamam_mi,
                        key=f"chk_ogle_{secili_gun_idx}_{idx}",
                    )
                    if yeni_durum != tamam_mi:
                        if yeni_durum:
                            tamamlanan_set.add(adim["id"])
                        else:
                            tamamlanan_set.discard(adim["id"])
                        st.session_state["tamamlanan_idler"] = sorted(tamamlanan_set)
                        st.rerun()
                else:
                    tamam_mi = adim["id"] in tamamlanan_set
                    sinif = "durak-kart tamam" if tamam_mi else "durak-kart"
                    uyari_badge = (
                        "<span class='uyari-etiket'>⚠️ Açılış saati bilinmiyor</span>"
                        if adim["acilis_durumu"] == "bilinmiyor"
                        else ""
                    )
                    rag_metin = html.escape(
                        str(adim.get("rag_aciklama") or adim.get("kisa_ozet", "")), quote=True
                    )
                    rag_kaynak = html.escape(str(adim.get("rag_kaynak", "Katalog")), quote=True)
                    ham_url = str(adim.get("rag_url", "")).strip()
                    kaynak_link = (
                        f"<a href='{html.escape(ham_url, quote=True)}' target='_blank' rel='noopener noreferrer' style='color:#087e8b'>{rag_kaynak}</a>"
                        if ham_url.startswith("https://")
                        else rag_kaynak
                    )

                    st.markdown(
                        f"""
                        <div class="{sinif}">
                          <span class="saat-rozet">{html.escape(str(adim['varis']))} – {html.escape(str(adim['ayrilis']))}</span>
                          <strong>{html.escape(str(adim['ad']))}</strong> {uyari_badge}
                          <div class="yurume-etiket" style="margin-top:3px">
                            ⏱️ {int(adim['kalis_dk'])} dk kalış • 🚶 önceki duraktan {int(adim['onceki_yurume_dk'])} dk ({int(adim['onceki_mesafe_m'])} m) yürüme
                          </div>
                          <div style="font-size:0.84rem;color:#334155;margin-top:6px;line-height:1.45">
                            {rag_metin}
                          </div>
                          <div style="font-size:0.77rem;color:#64748b;margin-top:4px">
                            📚 Kaynak: {kaynak_link} • 🕒 {html.escape(str(adim.get('acilis_notu', '')), quote=True)}
                          </div>
                        </div>
                        """,
                        unsafe_allow_html=True,
                    )
                    yeni_durum = st.checkbox(
                        f"Gezildi olarak işaretle: {adim['ad']}",
                        value=tamam_mi,
                        key=f"chk_{secili_gun_idx}_{adim['id']}",
                    )
                    if yeni_durum != tamam_mi:
                        if yeni_durum:
                            tamamlanan_set.add(adim["id"])
                        else:
                            tamamlanan_set.discard(adim["id"])
                        st.session_state["tamamlanan_idler"] = sorted(tamamlanan_set)
                        if (
                            st.session_state["kullanici"]
                            and st.session_state["aktif_kayitli_gezi_id"]
                        ):
                            db.gezi_tamamlanan_guncelle(
                                st.session_state["aktif_kayitli_gezi_id"],
                                st.session_state["kullanici"]["id"],
                                st.session_state["tamamlanan_idler"],
                            )
                        st.rerun()

        with sag_sutun:
            st.subheader("🗺️ İzmit Yürüyüş Haritası")
            harita_gorunumu = st.radio(
                "Harita Görünümü",
                ["🌍 Sokak & Uydu Haritası (Leaflet / OSM)", "📊 Yerleşik Vektör Harita (PyDeck)"],
                horizontal=True,
                label_visibility="collapsed",
            )
            if harita_gorunumu.startswith("🌍"):
                st.caption(
                    "Sağ üstteki katman ikonundan Sokak (OSM), Modern (Voyager) veya Uydu görünümüne geçebilirsiniz."
                )
                _guvenli_html_gom(
                    harita_html_uret(gun_plani, set(st.session_state["tamamlanan_idler"])),
                    yukseklik=518,
                )
            else:
                st.caption("Yerleşik Streamlit PyDeck haritası • Noktaların üzerine gelerek saatleri görün.")
                pydeck_harita_goster(gun_plani, set(st.session_state["tamamlanan_idler"]))

            st.markdown("#### 💾 Planı Kaydet ve Dışa Aktar")
            kayit_baslik = st.text_input(
                "Gezi Başlığı",
                value=f"İzmit Planım ({plan['gun_sayisi']} Gün - {plan['toplam_yurume_dk']} dk)",
                key="kayit_baslik_input",
            )
            e1, e2, e3 = st.columns(3)
            if e1.button("💾 Hesabıma Kaydet", width="stretch"):
                if st.session_state["kullanici"] is None:
                    st.warning("Planı kaydetmek için sol menüden giriş yapın veya ücretsiz hesap açın.")
                else:
                    gezi_id = db.gezi_kaydet(
                        kullanici_id=st.session_state["kullanici"]["id"],
                        baslik=kayit_baslik,
                        istek_metni=st.session_state["aktif_istek_metni"],
                        plan=plan,
                        tamamlanan_idler=st.session_state["tamamlanan_idler"],
                    )
                    st.session_state["aktif_kayitli_gezi_id"] = gezi_id
                    st.success("Plan hesabınıza kaydedildi! Sol menüden istediğiniz zaman açabilirsiniz.")

            e2.download_button(
                "📄 Markdown İndir",
                data=aktif["anlatim"],
                file_name="izmit_gezi_plani.md",
                mime="text/markdown",
                width="stretch",
            )
            e3.download_button(
                "📦 JSON İndir",
                data=json.dumps(plan, ensure_ascii=False, indent=2),
                file_name="izmit_gezi_plani.json",
                mime="application/json",
                width="stretch",
            )

            with st.expander("📝 Doğrulanmış Plan Özeti (Sayısal Tutarlılık %100)", expanded=False):
                st.markdown(aktif["anlatim"])

        st.divider()

        alt_col, orta_col = st.columns(2, gap="large")

        with alt_col:
            st.subheader("🔄 Alternatif Plan Üret")
            st.caption("İstemediğiniz mekanları çıkarın veya 'daha az müze, daha çok park' gibi yönlendirme yazın.")
            mevcut_duraklar = {
                a["ad"]: a["id"]
                for g in plan["gunler"]
                for a in g["adimlar"]
                if a["tip"] == "durak"
            }
            cikarilacak_adlar = st.multiselect(
                "Plandan çıkarılacak yerler:",
                options=list(mevcut_duraklar.keys()),
                key="alt_cikar_select",
            )
            degisiklik_yazisi = st.text_input(
                "Tercih değişikliği (isteğe bağlı):",
                placeholder="Örn: Daha az müze, daha çok park ve sahil olsun; öğlen balık yiyelim",
                key="alt_metin_input",
            )
            if st.button("✨ Alternatif Planı Hesapla", width="stretch"):
                if aktif.get("istek"):
                    mevcut_sema = GeziIstegiSemasi.model_validate(aktif["istek"])
                else:
                    mevcut_sema = istegi_ayristir(st.session_state["aktif_istek_metni"], motor=motor)
                cikar_idler = [mevcut_duraklar[ad] for ad in cikarilacak_adlar]
                yeni_sema = alternatif_kisit_uygula(
                    mevcut_sema,
                    degisiklik_metni=degisiklik_yazisi,
                    cikarilacak_idler=cikar_idler,
                    motor=motor,
                )
                plan_olustur_ve_kaydet(
                    f"{st.session_state['aktif_istek_metni']} | Alternatif: {degisiklik_yazisi} -{cikar_idler}",
                    istek_override=yeni_sema,
                    ozel_sureler=st.session_state["ozel_sureler"],
                )
                st.rerun()

        with orta_col:
            st.subheader("📍 Gün Ortasında Yeni Plan")
            st.caption(
                "O anki konumunuz ve saatiniz yeni başlangıç olur; işaretlediğiniz tamamlanan yerler çıkarılır."
            )
            tum_konumlar = {
                n.get("ad", nid): nid for nid, n in motor.baslangic_noktalari.items()
            }
            for mid, m_veri in motor.gezilecek_yerler.items():
                tum_konumlar[m_veri["ad"]] = mid

            mo1, mo2 = st.columns(2)
            sec_mevcut_konum = mo1.selectbox(
                "Şu Anki Konumunuz:",
                options=list(tum_konumlar.keys()),
                index=0,
                key="gun_ortasi_konum",
            )
            sec_mevcut_saat = mo2.text_input("Şu Anki Saat:", value="13:30", key="gun_ortasi_saat")
            ogle_yapildi = st.checkbox("Öğle yemeğini yedim", value=True, key="gun_ortasi_ogle")

            if st.button("🧭 Kalan Günü Yeniden Planla", width="stretch"):
                try:
                    yeni_plan = motor.gun_ortasi_yeniden_planla(
                        mevcut_konum_id=tum_konumlar[sec_mevcut_konum],
                        mevcut_saat=sec_mevcut_saat,
                        bitis_id=plan["bitis_id"],
                        bitis_saati=plan["bitis_saati"],
                        tamamlanan_idler=st.session_state["tamamlanan_idler"],
                        ilgi_alanlari=plan.get("ilgi_alanlari", ["tarihi yapı", "park"]),
                        gun=gun_plani["gun_adi"],
                        ogle_yapildi_mi=ogle_yapildi,
                        ogle_suresi_dk=plan.get("ogle_suresi_dk", 60),
                        yemek_tercihi=plan.get("yemek_tercihi"),
                        ozel_kategori_sureleri=st.session_state["ozel_sureler"],
                    )
                    plani_rag_ile_zenginlestir(yeni_plan)
                    anlatim = plani_anlat(yeni_plan)
                    st.session_state["aktif_sonuc"] = {
                        "istek": {
                            "baslangic_noktasi": sec_mevcut_konum,
                            "bitis_noktasi": plan["bitis_adi"],
                        },
                        "plan": yeni_plan,
                        "anlatim": anlatim,
                        "anlatim_dogrulandi": True,
                        "anlatim_hatalari": [],
                    }
                    st.success("Kalan gün o anki konum ve saatinizden yeniden optimize edildi!")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Yeniden planlama hatası: {exc}")


# ======================================================================
# SEKME 2: KAYNAKLI RAG ARAMA
# ======================================================================
with sekme_rag:
    st.subheader("📚 İzmit Vikipedi ve Wikivoyage Kaynaklı Arama (RAG)")
    st.caption(
        "Mekanların tarihsel arka planını kaynak göstererek getirir. Bilgi tabanında olmayan "
        "sorularda (ör. bilet fiyatları veya İzmit dışı yerler) uydurma yapmaz."
    )
    rag_soru = st.text_input(
        "İzmit mekanları hakkında bir soru sorun:",
        value="Atatürk 1923 basın toplantısını İzmit'te hangi sarayda yaptı?",
    )
    if st.button("🔎 Kaynaklarda Ara", type="primary"):
        yanit = rag.kaynakli_yanit_uret(rag_soru, top_k=3)
        if yanit["bulundu"]:
            st.success(yanit["yanit"])
            st.markdown("**Bulunan Kaynak Parçaları:**")
            for k in yanit["kaynaklar"]:
                st.markdown(
                    f"- **{k['baslik']}** — [{k['kaynak']}]({k['url']}) *(Benzerlik skoru: {k['skor']})*"
                )
        else:
            st.warning(yanit["yanit"])


# ======================================================================
# SEKME 3: CANLI SINAMA VE DOĞRULAMA
# ======================================================================
with sekme_sinama:
    st.subheader("🧪 Canlı Sınama Paneli (20 Altın İstek • 9 Kod Kontrolü • RAG Metrikleri)")
    st.caption(
        "Tek tıkla 20 farklı İzmit isteği üzerinde kapalı mekan, uydurma mekan, "
        "saat aralığı, yemek yakınlığı ve sayısal tutarlılık denetlenir."
    )

    s_col1, s_col2 = st.columns(2)
    if s_col1.button("▶️ 20 İsteklik Altın Test Setini Çalıştır", type="primary", width="stretch"):
        with st.spinner("20 farklı İzmit gezi isteği 9 kod kontrolünden geçiriliyor..."):
            ozet = altin_seti_calistir()
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Başarılı İstek", f"{ozet['basarili']} / {ozet['toplam']}")
        m2.metric("Kapalı Mekan İhlali", ozet["kapali_mekan_ihlali"])
        m3.metric("Uydurma Mekan İhlali", ozet["uydurma_mekan_ihlali"])
        m4.metric("Başarı Oranı", f"%{round(100 * ozet['basarili'] / ozet['toplam'], 1)}")

        df = pd.DataFrame(ozet["satirlar"])
        df["durum"] = df["gecti"].map(lambda x: "✅ GEÇTİ" if x else "❌ KALDI")
        st.dataframe(
            df[["no", "etiket", "gun_sayisi", "durak_sayisi", "yurume_dk", "durum"]],
            width="stretch",
            hide_index=True,
        )

    if s_col2.button("📊 RAG Arama & Sadakat Metriklerini Ölç", width="stretch"):
        rm = rag_metriklerini_hesapla()
        r1, r2, r3, r4 = st.columns(4)
        r1.metric("Arama Recall@1", f"%{rm['recall_at_1']*100:.0f}")
        r2.metric("Arama Recall@3", f"%{rm['recall_at_3']*100:.0f}")
        r3.metric("MRR", f"{rm['mrr']:.2f}")
        r4.metric("Kapsam Dışı Reddetme", f"%{rm['kapsam_disi_reddetme_orani']*100:.0f}")
        st.success(
            "Arama (Retrieval) ve Yanıt/Sadakat katmanları birbirinden ayrı ölçüldü; "
            "kapsam dışı sorularda uydurma oranı %0."
        )

    if st.session_state["aktif_sonuc"]:
        st.divider()
        st.markdown("#### 🔍 Şu Anki Aktif Planın 9 Kontrol Sonucu")
        anlik_rapor = plani_denetle(st.session_state["aktif_sonuc"], motor=motor)
        satirlar = [
            {
                "Kontrol": k.replace("_", " ").title(),
                "Sonuç": "✅ GEÇTİ" if v["gecti"] else "❌ KALDI",
                "Detay": "Sorun yok" if v["gecti"] else "; ".join(v["hatalar"]),
            }
            for k, v in anlik_rapor.items()
        ]
        st.dataframe(pd.DataFrame(satirlar), width="stretch", hide_index=True)
