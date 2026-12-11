"""Zamanlı görevler: YALNIZ OKUMA. Pazaryerine stok/fiyat göndermez, stoğu düşmez.

Görevler: urunler (ürün/ilan çekme), siparisler (sipariş okuma), rapor (günlük özet dosyası).
"""
import json
import time
from datetime import datetime, timedelta
from pathlib import Path

from . import db, islemler, muhasebe
from .pazaryerleri import PazarHatasi, pazar_bul, pazarlar

KLASOR = Path(__file__).resolve().parent.parent
RAPOR_KLASOR = KLASOR / "muhasebe"

VARSAYILAN = {
    "urunler": {"ad": "Ürün ve ilanları oku", "aralik": 60, "acik": True},
    "siparisler": {"ad": "Siparişleri oku", "aralik": 15, "acik": True},
    "rapor": {"ad": "Günlük rapor yaz", "aralik": 1440, "acik": True},
}


def gorevler():
    kayitli = db.ayar_al("zamanli_gorevler", {}) or {}
    out = {}
    for k, v in VARSAYILAN.items():
        out[k] = {**v, **kayitli.get(k, {})}
    return out


def gorev_ayarla(k, **kw):
    kayitli = db.ayar_al("zamanli_gorevler", {}) or {}
    kayitli.setdefault(k, {}).update(kw)
    db.ayar_yaz("zamanli_gorevler", kayitli)


def _siparis_oku(kod, gun=3):
    """Siparişleri kaydeder. Stoktan DÜŞMEZ (salt okuma)."""
    siparisler = pazar_bul(kod).siparisleri_getir(gun)
    yeni = 0
    with db.baglan() as c:
        for s in siparisler:
            if c.execute("SELECT 1 FROM siparisler WHERE pazar=? AND paket_id=?", (kod, s.paket_id)).fetchone():
                c.execute("UPDATE siparisler SET durum=? WHERE pazar=? AND paket_id=?", (s.durum, kod, s.paket_id))
                continue
            yeni += 1
            c.execute("INSERT INTO siparisler VALUES(?,?,?,?,?,?,?,?,?)",
                      (kod, s.paket_id, s.siparis_no, s.tarih, s.musteri, s.durum, s.tutar,
                       json.dumps(s.satirlar, ensure_ascii=False), 0))
    return len(siparisler), yeni


def rapor_yaz():
    RAPOR_KLASOR.mkdir(exist_ok=True)
    bugun = datetime.now().date()
    bas = (bugun - timedelta(days=30)).isoformat()
    o = muhasebe.ozet(bas, bugun.isoformat())
    yol = RAPOR_KLASOR / f"rapor_{bugun.isoformat()}.md"
    yol.write_text(
        f"# MEDIKALONE rapor {bugun}\n\nSon 30 gün\n\n"
        + "\n".join(f"- {k}: {v:,.2f}" if isinstance(v, float) else f"- {k}: {v}" for k, v in o.items()),
        encoding="utf-8")
    return str(yol.name)


def calistir(k):
    """Tek görevi çalıştırır, sonucu kayda yazar. Hata görevi durdurmaz."""
    try:
        if k == "urunler":
            parca = []
            for p in pazarlar():
                if p.hazir():
                    n, y = islemler.urunleri_cek(p.kod)
                    parca.append(f"{p.ad}:{n}")
            sonuc = "ürün " + ", ".join(parca)
        elif k == "siparisler":
            parca = []
            for p in pazarlar():
                if p.hazir():
                    t, y = _siparis_oku(p.kod)
                    parca.append(f"{p.ad}:{t}/{y} yeni")
            sonuc = "sipariş " + ", ".join(parca)
        elif k == "rapor":
            sonuc = "yazıldı " + rapor_yaz()
        else:
            return "bilinmeyen görev"
    except (PazarHatasi, Exception) as e:  # noqa: BLE001
        sonuc = f"HATA: {e}"
    gorev_ayarla(k, son=db.simdi(), son_sonuc=sonuc)
    db.kayit_ekle("-", f"zamanlı:{k}", sonuc)
    return sonuc


def zamani_gelenler():
    simdi = datetime.now()
    for k, g in gorevler().items():
        if not g["acik"]:
            continue
        son = g.get("son")
        if not son or simdi - datetime.strptime(son, "%Y-%m-%d %H:%M:%S") >= timedelta(minutes=g["aralik"]):
            yield k


def dongu():
    db.kur()
    muhasebe.kur()
    while True:
        for k in list(zamani_gelenler()):
            print(f"[{db.simdi()}] {k}: {calistir(k)}", flush=True)
        time.sleep(60)
