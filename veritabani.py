"""
Kocaeli (Gebze & Darıca) Rota Planlayıcı — Kullanıcı Girişi, Kayıtlı Geziler, Önbellek ve Kota Yönetimi.

Güvenlik İlkeleri (Açık Kaynak GitHub Deposu Uyumlu):
- Sıfır kurulumlu yerel SQLite (`veri/uygulama.db`) kullanır; bu dosya `.gitignore` ile depodan hariç tutulur.
- Parolalar kriptografik rastgele tuz (`secrets.token_hex`) ve 200.000 iterasyonlu PBKDF2-HMAC-SHA256
  ile özetlenir, `hmac.compare_digest` ile sabit zamanda doğrulanır.
- Tüm SQL sorguları parametreli (`?`) çalıştırılır (SQL Injection koruması).
- Kullanıcının e-posta adresi YALNIZ giriş ve kayıtlı gezi sahipliği için kullanılır;
  arayüzde maskelenir ve hiçbir zaman dil modeline gönderilmez.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import sqlite3
from datetime import date, datetime
from pathlib import Path
from typing import Any

PROJE_KOKU = Path(__file__).resolve().parent
DB_YOLU = PROJE_KOKU / "veri" / "uygulama.db"


class YerelVeritabani:
    """Hesap, kayıtlı gezi, yanıt önbelleği ve günlük kota deposu."""

    def __init__(self, db_yolu: Path = DB_YOLU) -> None:
        self.db_yolu = Path(db_yolu)
        self.db_yolu.parent.mkdir(parents=True, exist_ok=True)
        self._semayi_kur()

    def _baglan(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_yolu)
        conn.row_factory = sqlite3.Row
        return conn

    def _semayi_kur(self) -> None:
        with self._baglan() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS kullanicilar (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    eposta TEXT UNIQUE NOT NULL,
                    ad_soyad TEXT NOT NULL,
                    sifre_hash TEXT NOT NULL,
                    tuz TEXT NOT NULL,
                    olusturma_tarihi TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS kayitli_geziler (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    kullanici_id INTEGER NOT NULL,
                    baslik TEXT NOT NULL,
                    istek_metni TEXT NOT NULL,
                    plan_json TEXT NOT NULL,
                    tamamlanan_json TEXT NOT NULL DEFAULT '[]',
                    olusturma_tarihi TEXT NOT NULL,
                    guncelleme_tarihi TEXT NOT NULL,
                    FOREIGN KEY (kullanici_id) REFERENCES kullanicilar(id)
                );

                CREATE TABLE IF NOT EXISTS istek_onbellegi (
                    istek_hash TEXT PRIMARY KEY,
                    yanit_json TEXT NOT NULL,
                    olusturma_tarihi TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS gunluk_kota (
                    ziyaretci_anahtari TEXT NOT NULL,
                    tarih TEXT NOT NULL,
                    sayac INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY (ziyaretci_anahtari, tarih)
                );
                """
            )

    @staticmethod
    def _sifre_ozetle(sifre: str, tuz: str) -> str:
        return hashlib.pbkdf2_hmac(
            "sha256", sifre.encode("utf-8"), tuz.encode("utf-8"), 200_000
        ).hex()

    def kayit_ol(self, eposta: str, ad_soyad: str, sifre: str) -> tuple[bool, str, dict[str, Any] | None]:
        temiz_eposta = eposta.strip().lower()
        if "@" not in temiz_eposta or "." not in temiz_eposta or len(temiz_eposta) > 120:
            return False, "Geçerli bir e-posta adresi giriniz.", None
        if len(sifre) < 6:
            return False, "Şifre en az 6 karakter olmalıdır.", None

        temiz_ad = (ad_soyad.strip() or "Gezgin")[:60]
        tuz = secrets.token_hex(16)
        ozet = self._sifre_ozetle(sifre, tuz)
        simdi = datetime.now().isoformat(timespec="seconds")
        try:
            with self._baglan() as conn:
                cur = conn.execute(
                    """
                    INSERT INTO kullanicilar (eposta, ad_soyad, sifre_hash, tuz, olusturma_tarihi)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (temiz_eposta, temiz_ad, ozet, tuz, simdi),
                )
                uid = int(cur.lastrowid)
            return True, "Hesap oluşturuldu ve giriş yapıldı.", {
                "id": uid,
                "ad_soyad": temiz_ad,
                "eposta_maskeli": self._eposta_maskele(temiz_eposta),
            }
        except sqlite3.IntegrityError:
            return False, "Bu e-posta adresi zaten kayıtlı.", None

    def giris_yap(self, eposta: str, sifre: str) -> tuple[bool, str, dict[str, Any] | None]:
        temiz_eposta = eposta.strip().lower()
        with self._baglan() as conn:
            satir = conn.execute(
                "SELECT id, eposta, ad_soyad, sifre_hash, tuz FROM kullanicilar WHERE eposta = ?",
                (temiz_eposta,),
            ).fetchone()
        if satir is None:
            return False, "E-posta veya şifre hatalı.", None
        beklenen = self._sifre_ozetle(sifre, satir["tuz"])
        if not hmac.compare_digest(beklenen, satir["sifre_hash"]):
            return False, "E-posta veya şifre hatalı.", None
        return True, "Giriş başarılı.", {
            "id": int(satir["id"]),
            "ad_soyad": satir["ad_soyad"],
            "eposta_maskeli": self._eposta_maskele(satir["eposta"]),
        }

    @staticmethod
    def _eposta_maskele(eposta: str) -> str:
        ad, _, alan = eposta.partition("@")
        if not ad:
            return "***"
        if len(ad) <= 2:
            return f"{ad[0]}***@{alan}"
        return f"{ad[:2]}***@{alan}"

    def gezi_kaydet(
        self,
        kullanici_id: int,
        baslik: str,
        istek_metni: str,
        plan: dict[str, Any],
        tamamlanan_idler: list[str] | None = None,
    ) -> int:
        simdi = datetime.now().isoformat(timespec="seconds")
        temiz_baslik = (baslik.strip() or f"Gebze & Darıca Gezisi ({date.today().isoformat()})")[:120]
        with self._baglan() as conn:
            cur = conn.execute(
                """
                INSERT INTO kayitli_geziler
                (kullanici_id, baslik, istek_metni, plan_json, tamamlanan_json, olusturma_tarihi, guncelleme_tarihi)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    kullanici_id,
                    temiz_baslik,
                    istek_metni[:2000],
                    json.dumps(plan, ensure_ascii=False),
                    json.dumps(tamamlanan_idler or [], ensure_ascii=False),
                    simdi,
                    simdi,
                ),
            )
            return int(cur.lastrowid)

    def gezileri_listele(self, kullanici_id: int) -> list[dict[str, Any]]:
        with self._baglan() as conn:
            satirlar = conn.execute(
                """
                SELECT id, baslik, istek_metni, plan_json, tamamlanan_json, olusturma_tarihi, guncelleme_tarihi
                FROM kayitli_geziler
                WHERE kullanici_id = ?
                ORDER BY guncelleme_tarihi DESC
                """,
                (kullanici_id,),
            ).fetchall()
        sonuc: list[dict[str, Any]] = []
        for s in satirlar:
            sonuc.append(
                {
                    "id": int(s["id"]),
                    "baslik": s["baslik"],
                    "istek_metni": s["istek_metni"],
                    "plan": json.loads(s["plan_json"]),
                    "tamamlanan_idler": json.loads(s["tamamlanan_json"]),
                    "olusturma_tarihi": s["olusturma_tarihi"],
                    "guncelleme_tarihi": s["guncelleme_tarihi"],
                }
            )
        return sonuc

    def gezi_tamamlanan_guncelle(
        self, gezi_id: int, kullanici_id: int, tamamlanan_idler: list[str], plan: dict[str, Any] | None = None
    ) -> None:
        simdi = datetime.now().isoformat(timespec="seconds")
        with self._baglan() as conn:
            if plan is not None:
                conn.execute(
                    """
                    UPDATE kayitli_geziler
                    SET tamamlanan_json = ?, plan_json = ?, guncelleme_tarihi = ?
                    WHERE id = ? AND kullanici_id = ?
                    """,
                    (
                        json.dumps(tamamlanan_idler, ensure_ascii=False),
                        json.dumps(plan, ensure_ascii=False),
                        simdi,
                        gezi_id,
                        kullanici_id,
                    ),
                )
            else:
                conn.execute(
                    """
                    UPDATE kayitli_geziler
                    SET tamamlanan_json = ?, guncelleme_tarihi = ?
                    WHERE id = ? AND kullanici_id = ?
                    """,
                    (json.dumps(tamamlanan_idler, ensure_ascii=False), simdi, gezi_id, kullanici_id),
                )

    def gezi_sil(self, gezi_id: int, kullanici_id: int) -> None:
        with self._baglan() as conn:
            conn.execute(
                "DELETE FROM kayitli_geziler WHERE id = ? AND kullanici_id = ?",
                (gezi_id, kullanici_id),
            )

    @staticmethod
    def istek_ozeti(parametreler: dict[str, Any]) -> str:
        ham = json.dumps(parametreler, ensure_ascii=False, sort_keys=True)
        return hashlib.sha256(ham.encode("utf-8")).hexdigest()

    def onbellekten_al(self, istek_hash: str) -> dict[str, Any] | None:
        with self._baglan() as conn:
            satir = conn.execute(
                "SELECT yanit_json FROM istek_onbellegi WHERE istek_hash = ?",
                (istek_hash,),
            ).fetchone()
        if satir:
            return json.loads(satir["yanit_json"])
        return None

    def onbellege_yaz(self, istek_hash: str, yanit: dict[str, Any]) -> None:
        simdi = datetime.now().isoformat(timespec="seconds")
        with self._baglan() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO istek_onbellegi (istek_hash, yanit_json, olusturma_tarihi)
                VALUES (?, ?, ?)
                """,
                (istek_hash, json.dumps(yanit, ensure_ascii=False), simdi),
            )

    def kota_kontrol_ve_artir(self, ziyaretci_anahtari: str) -> tuple[bool, int, int]:
        """Dönüş: (izinli_mi, kullanilan, limit)."""
        try:
            limit = max(1, int(os.getenv("GUNLUK_ISTEK_LIMITI", "30")))
        except ValueError:
            limit = 30
        bugun = date.today().isoformat()
        with self._baglan() as conn:
            satir = conn.execute(
                "SELECT sayac FROM gunluk_kota WHERE ziyaretci_anahtari = ? AND tarih = ?",
                (ziyaretci_anahtari, bugun),
            ).fetchone()
            mevcut = int(satir["sayac"]) if satir else 0
            if mevcut >= limit:
                return False, mevcut, limit
            yeni = mevcut + 1
            conn.execute(
                """
                INSERT OR REPLACE INTO gunluk_kota (ziyaretci_anahtari, tarih, sayac)
                VALUES (?, ?, ?)
                """,
                (ziyaretci_anahtari, bugun, yeni),
            )
        return True, yeni, limit


_TEKIL_DB: YerelVeritabani | None = None


def veritabani_al() -> YerelVeritabani:
    global _TEKIL_DB
    if _TEKIL_DB is None:
        _TEKIL_DB = YerelVeritabani()
    return _TEKIL_DB
