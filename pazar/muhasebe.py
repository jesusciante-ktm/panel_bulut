"""Muhasebe: gelir, gider, kâr. Sadece yerel veriyi okur/yazar, pazaryerine bir şey göndermez."""
import json

import pandas as pd

from . import db
from .islemler import ana_sku

IPTAL = ("cancelled", "canceled", "iptal", "returned", "iade", "unsupplied", "undelivered")


_KURULDU = False  # tablolar süreç başına bir kez kurulur (her çağrıda buluta yazmayalım)


def kur():
    global _KURULDU
    if _KURULDU:
        return
    with db.baglan() as c:
        c.executescript("""
            CREATE TABLE IF NOT EXISTS maliyet(sku TEXT PRIMARY KEY, alis REAL DEFAULT 0, kdv REAL DEFAULT 20);
            CREATE TABLE IF NOT EXISTS gider(
                id INTEGER PRIMARY KEY AUTOINCREMENT, tarih TEXT, kalem TEXT, tutar REAL, aciklama TEXT);
        """)
    _KURULDU = True


def komisyon(kod):
    return float(db.ayar_al(f"komisyon_{kod}", 0) or 0)


def kargo(kod):
    return float(db.ayar_al(f"kargo_{kod}", 0) or 0)


def _iptal(durum):
    return (durum or "").strip().lower() in IPTAL


def satirlar_tablosu(bas=None, bit=None):
    """Her sipariş satırı için: gelir, alış, komisyon, kargo, net kâr. Maliyeti olmayan satır 'maliyet_yok'."""
    kur()
    with db.baglan() as c:
        sql = "SELECT * FROM siparisler"
        args = []
        if bas and bit:
            sql += " WHERE substr(tarih,1,10) BETWEEN ? AND ?"
            args = [bas, bit]
        siparisler = c.execute(sql, args).fetchall()
        maliyet = {r["sku"]: r for r in c.execute("SELECT * FROM maliyet")}
        rows = []
        for s in siparisler:
            if _iptal(s["durum"]):
                continue
            satirlar = json.loads(s["satirlar"] or "[]")
            kargo_pay = kargo(s["pazar"]) / max(len(satirlar), 1)
            for l in satirlar:
                ana = ana_sku(c, s["pazar"], l["sku"])
                adet = l.get("adet") or 0
                gelir = (l.get("fiyat") or 0) * adet
                m = maliyet.get(ana)
                alis = (m["alis"] * adet) if m and m["alis"] else None
                kom = gelir * komisyon(s["pazar"]) / 100
                kar = None if alis is None else gelir - alis - kom - kargo_pay
                rows.append({"tarih": (s["tarih"] or "")[:10], "pazar": s["pazar"], "siparis_no": s["siparis_no"],
                             "sku": ana, "ürün": l.get("ad") or l["sku"], "adet": adet, "gelir": gelir,
                             "alış": alis, "komisyon": kom, "kargo": kargo_pay, "net kâr": kar})
    cols = ["tarih", "pazar", "siparis_no", "sku", "ürün", "adet", "gelir", "alış", "komisyon", "kargo", "net kâr"]
    return pd.DataFrame(rows, columns=cols)


def giderler(bas=None, bit=None):
    kur()
    with db.baglan() as c:
        sql, args = "SELECT * FROM gider", []
        if bas and bit:
            sql += " WHERE tarih BETWEEN ? AND ?"
            args = [bas, bit]
        return pd.read_sql_query(sql + " ORDER BY tarih DESC", c, params=args)


def gider_ekle(tarih, kalem, tutar, aciklama=""):
    kur()
    with db.baglan() as c:
        c.execute("INSERT INTO gider(tarih,kalem,tutar,aciklama) VALUES(?,?,?,?)",
                  (tarih, kalem, float(tutar), aciklama))


def gider_sil(gid):
    with db.baglan() as c:
        c.execute("DELETE FROM gider WHERE id=?", (int(gid),))


def maliyet_yaz(sku, alis, kdv=20):
    kur()
    with db.baglan() as c:
        c.execute("INSERT INTO maliyet(sku,alis,kdv) VALUES(?,?,?) ON CONFLICT(sku) DO UPDATE SET "
                  "alis=excluded.alis, kdv=excluded.kdv", (sku, float(alis), float(kdv)))


def ozet(bas=None, bit=None):
    t = satirlar_tablosu(bas, bit)
    g = giderler(bas, bit)
    gelir = float(t["gelir"].sum())
    kom = float(t["komisyon"].sum())
    kg = float(t["kargo"].sum())
    maliyetli = t.dropna(subset=["alış"])
    alis = float(maliyetli["alış"].sum())
    gider = float(g["tutar"].sum()) if not g.empty else 0.0
    brut = float(maliyetli["net kâr"].sum())
    return {"gelir": gelir, "komisyon": kom, "kargo": kg, "alış": alis, "gider": gider,
            "brüt kâr": brut, "net": brut - gider, "satır": len(t), "maliyeti yok": len(t) - len(maliyetli)}


def urun_karlari(bas=None, bit=None):
    t = satirlar_tablosu(bas, bit)
    if t.empty:
        return t
    g = t.groupby(["sku", "ürün"], as_index=False).agg(
        adet=("adet", "sum"), gelir=("gelir", "sum"), alış=("alış", "sum"),
        komisyon=("komisyon", "sum"), kargo=("kargo", "sum"), kar=("net kâr", "sum"))
    g["marj %"] = (g["kar"] / g["gelir"] * 100).where(g["gelir"] > 0)
    return g.sort_values("gelir", ascending=False)
