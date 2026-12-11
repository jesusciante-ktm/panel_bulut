"""İş mantığı: ürünleri çek, siparişleri çek, stok/fiyat farklarını bul ve gönder."""
import json
import os

from . import db
from .pazaryerleri import PazarHatasi, pazar_bul, pazarlar


def canli_mod():
    return (os.getenv("CANLI_MOD") or "hayir").strip().lower() in ("evet", "true", "1", "yes")


def stok_gonderimi_acik():
    return bool(db.ayar_al("stok_gonder", False))


def fiyat_gonderimi_acik():
    return bool(db.ayar_al("fiyat_gonder", False))


def fiyat_farki(kod):
    return float(db.ayar_al(f"fiyat_fark_{kod}", 0) or 0)


def ana_sku(c, kod, pazar_sku):
    """Pazaryerindeki stok kodunu ana stok koduna çevirir (eşleştirme varsa)."""
    r = c.execute("SELECT ana_sku FROM baglanti WHERE pazar=? AND pazar_sku=?", (kod, pazar_sku)).fetchone()
    return r["ana_sku"] if r else pazar_sku


def eslestir(kod, pazar_sku, yeni_ana):
    """Bir pazaryeri ürününü ana ürüne bağlar. Boşta kalan ana ürünü siler."""
    with db.baglan() as c:
        eski = c.execute("SELECT * FROM eslesme WHERE pazar=? AND pazar_sku=?", (kod, pazar_sku)).fetchone()
        if not eski or eski["sku"] == yeni_ana:
            return False
        if c.execute("SELECT 1 FROM eslesme WHERE pazar=? AND sku=?", (kod, yeni_ana)).fetchone():
            raise ValueError(f"'{yeni_ana}' bu pazaryerinde zaten başka bir ürüne bağlı.")
        c.execute("INSERT INTO baglanti VALUES(?,?,?) ON CONFLICT(pazar, pazar_sku) "
                  "DO UPDATE SET ana_sku=excluded.ana_sku", (kod, pazar_sku, yeni_ana))
        c.execute("UPDATE eslesme SET sku=? WHERE pazar=? AND pazar_sku=?", (yeni_ana, kod, pazar_sku))
        c.execute("INSERT OR IGNORE INTO urunler(sku, ad, stok, fiyat, guncelleme) VALUES(?,?,?,?,?)",
                  (yeni_ana, eski["ad"] or yeni_ana, eski["pazar_stok"] or 0, eski["pazar_fiyat"] or 0,
                   db.simdi()))
        c.execute("DELETE FROM urunler WHERE sku=? AND sku NOT IN (SELECT sku FROM eslesme)", (eski["sku"],))
    db.kayit_ekle(kod, "eşleştirme", f"{pazar_sku} -> {yeni_ana}")
    return True


# ------------------------------------------------------------------ ürünler
def urunleri_cek(kod):
    p = pazar_bul(kod)
    urunler = p.urunleri_getir()
    yeni = 0
    with db.baglan() as c:
        for u in urunler:
            if not u.sku:
                continue
            ana = ana_sku(c, kod, u.sku)
            c.execute(
                "INSERT INTO eslesme(pazar, sku, pazar_ref, ad, pazar_stok, pazar_fiyat, pazar_sku) "
                "VALUES(?,?,?,?,?,?,?) "
                "ON CONFLICT(pazar, sku) DO UPDATE SET pazar_ref=excluded.pazar_ref, ad=excluded.ad, "
                "pazar_stok=excluded.pazar_stok, pazar_fiyat=excluded.pazar_fiyat, pazar_sku=excluded.pazar_sku",
                (kod, ana, u.ref, u.ad, u.stok, u.fiyat, u.sku),
            )
            cur = c.execute(
                "INSERT OR IGNORE INTO urunler(sku, ad, stok, fiyat, guncelleme) VALUES(?,?,?,?,?)",
                (ana, u.ad or f"({p.ad}) {u.sku}", u.stok, u.fiyat, db.simdi()),
            )
            yeni += cur.rowcount
            if u.ad and kod == "trendyol":  # ana ürün adı Trendyol'dakidir
                c.execute("UPDATE urunler SET ad=? WHERE sku=?", (u.ad, ana))
            elif u.ad:  # adı sonradan gelen ürünlerin geçici adını düzelt
                c.execute("UPDATE urunler SET ad=? WHERE sku=? AND ad LIKE '(%'", (u.ad, ana))
    db.kayit_ekle(kod, "ürün çekme", f"{len(urunler)} ürün geldi, {yeni} yeni ürün eklendi")
    return len(urunler), yeni


# --------------------------------------------------------------- siparişler
def siparisleri_cek(kod, gun=7):
    """Yeni siparişleri kaydeder ve stoktan düşer.

    İlk çekimde eski siparişler sadece kaydedilir, stoktan düşülmez.
    Böylece geçmiş siparişler stoğu bozmaz.
    """
    p = pazar_bul(kod)
    siparisler = p.siparisleri_getir(gun)
    ilk_kez = not db.ayar_al(f"ilk_cekim_{kod}", False)
    yeni = dusulen = 0
    with db.baglan() as c:
        for s in siparisler:
            var = c.execute("SELECT 1 FROM siparisler WHERE pazar=? AND paket_id=?",
                            (kod, s.paket_id)).fetchone()
            if var:
                c.execute("UPDATE siparisler SET durum=? WHERE pazar=? AND paket_id=?",
                          (s.durum, kod, s.paket_id))
                continue
            yeni += 1
            dus = not ilk_kez and not s.iptal
            if dus:
                for l in s.satirlar:
                    cur = c.execute(
                        "UPDATE urunler SET stok=MAX(stok-?, 0), guncelleme=? WHERE sku=?",
                        (l["adet"], db.simdi(), ana_sku(c, kod, l["sku"])))
                    dusulen += cur.rowcount
            c.execute(
                "INSERT INTO siparisler VALUES(?,?,?,?,?,?,?,?,?)",
                (kod, s.paket_id, s.siparis_no, s.tarih, s.musteri, s.durum, s.tutar,
                 json.dumps(s.satirlar, ensure_ascii=False), 1),
            )
    db.ayar_yaz(f"ilk_cekim_{kod}", True)
    not_ = " (ilk çekim: stoktan düşülmedi)" if ilk_kez else ""
    db.kayit_ekle(kod, "sipariş çekme", f"{len(siparisler)} sipariş geldi, {yeni} yeni, "
                                        f"{dusulen} ürün stoğu düşüldü{not_}")
    return len(siparisler), yeni, dusulen, ilk_kez


# ------------------------------------------------------------------ senkron
def farklari_bul():
    """Merkezdeki stok/fiyat ile pazaryerindeki arasındaki farkları listeler."""
    with db.baglan() as c:
        satirlar = c.execute(
            "SELECT e.pazar, e.sku, e.pazar_sku, e.pazar_ref, e.pazar_stok, e.pazar_fiyat, "
            "u.ad, u.stok, u.fiyat "
            "FROM eslesme e JOIN urunler u ON u.sku = e.sku ORDER BY e.pazar, e.sku").fetchall()
    fiyat_acik = fiyat_gonderimi_acik()
    stok_acik = stok_gonderimi_acik()
    farklar = []
    for r in satirlar:
        oran = fiyat_farki(r["pazar"])
        hedef_fiyat = round(r["fiyat"] * (1 + oran / 100), 2) if r["fiyat"] else (r["pazar_fiyat"] or 0)
        if not fiyat_acik:  # fiyat gönderimi kapalıysa pazaryerindeki fiyat aynen kalır
            hedef_fiyat = r["pazar_fiyat"] or 0
        fiyat_degisti = abs(hedef_fiyat - (r["pazar_fiyat"] or 0)) >= 0.01 and hedef_fiyat > 0
        hedef_stok = int(r["stok"] or 0) if stok_acik else int(r["pazar_stok"] or 0)
        stok_degisti = hedef_stok != int(r["pazar_stok"] or 0)
        if stok_degisti or fiyat_degisti:
            farklar.append({
                # "sku" pazaryerine giden koddur; "ana_sku" bizim kodumuz
                "pazar": r["pazar"], "sku": r["pazar_sku"] or r["sku"], "ana_sku": r["sku"],
                "ref": r["pazar_ref"], "ad": r["ad"],
                "mevcut_stok": r["pazar_stok"], "stok": hedef_stok,
                "mevcut_fiyat": r["pazar_fiyat"], "fiyat": hedef_fiyat,
                "fiyat_degisti": fiyat_degisti,
            })
    return farklar


def farklari_gonder(farklar):
    """Farkları pazaryerlerine gönderir. TEST modunda hiçbir şey göndermez."""
    sonuclar = {}
    if not canli_mod():
        for f in farklar:
            sonuclar.setdefault(f["pazar"], "TEST MODU: gönderilmedi")
        db.kayit_ekle("-", "senkron", f"TEST MODU: {len(farklar)} değişiklik gönderilmedi")
        return sonuclar
    gruplu = {}
    for f in farklar:
        gruplu.setdefault(f["pazar"], []).append(f)
    for kod, kalemler in gruplu.items():
        try:
            mesaj = pazar_bul(kod).stok_fiyat_gonder(kalemler)
            with db.baglan() as c:
                for k in kalemler:
                    c.execute("UPDATE eslesme SET pazar_stok=?, pazar_fiyat=? WHERE pazar=? AND sku=?",
                              (k["stok"], k["fiyat"], kod, k["ana_sku"]))
            sonuclar[kod] = f"{len(kalemler)} ürün. {mesaj}"
        except PazarHatasi as e:
            sonuclar[kod] = f"HATA: {e}"
        db.kayit_ekle(kod, "senkron", sonuclar[kod])
    return sonuclar


def tam_dongu(gun=2):
    """Otomatik çalışma: tüm hazır pazarlardan sipariş çek, sonra farkları gönder."""
    for p in pazarlar():
        if not p.hazir():
            continue
        try:
            siparisleri_cek(p.kod, gun)
        except PazarHatasi as e:
            db.kayit_ekle(p.kod, "sipariş çekme", f"HATA: {e}")
    return farklari_gonder(farklari_bul())
