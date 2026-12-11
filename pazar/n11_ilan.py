"""Trendyol ilanlarından N11 ilan taslağı hazırlar ve (onaylanırsa) N11'e gönderir.

Akış:
  1. taslaklari_hazirla(): Trendyol'daki ürünleri okur, N11 taslağı üretir, veritabanına yazar.
  2. Panelde taslaklar gözden geçirilir, eksik zorunlu alanlar seçilir.
  3. gonder(): Sadece onaylanan taslakları N11'e yollar (CANLI_MOD=evet gerekir).
"""
import json
import os

from . import db
from .pazaryerleri import N11, PazarHatasi, Trendyol, _env, istek

# Trendyol kategori adı -> N11 yaprak kategori (id, ad)
KATEGORI = {
    "Lavabo": (1001597, "Banyo ve Aksesuarları > Lavabo & Eviyeler"),
    "Galoş": (1090102, "Sağlık Ürünleri > Tek Kullanımlık Ürünler"),
    "Sporcu Bandı": (1002637, "İlk Yardım & Medikal > Sargı Bezi, Bandaj, Flaster"),
    "Yatak Koruyucu": (1159156, "Sağlık Ürünleri > Yatak Koruyucu"),
    "Hasta Yatağı": (1159156, "Sağlık Ürünleri > Yatak Koruyucu"),
    "Saç Bonesi": (1090102, "Sağlık Ürünleri > Tek Kullanımlık Ürünler"),
}
# Başlıkta geçen kelimeye göre özel kategori (genel eşleşmeden önce bakılır)
BASLIK_KATEGORI = {
    "sifon": (1000582, "Banyo ve Aksesuarları > Diğer Banyo ve Aksesuarları"),
}
# Trendyol'da olmayan ama N11'in zorunlu istediği bilgiler (kategori id -> özellik)
KATEGORI_VARSAYILAN = {
    1001597: {"Materyal": "Paslanmaz Çelik"},  # seyyar lavabolar
}
# Kargoya verme süresi (gün): seyyar lavabolar 2, diğerleri 1
HAZIRLIK_GUNU = {1001597: 2}
VARSAYILAN_HAZIRLIK = 1
# N11'e açılmayacak ürünler (elektronik)
HARIC_KATEGORI = {"Oyuncu Dizüstü Bilgisayarı", "Güvenlik Cihazı"}

# N11'in başlıkta kabul etmediği ifadeler (sağlık iddiası vb.). Başlıktan çıkarılır.
YASAK_IFADELER = ["Ağrı Bandı", "Ağrı Kesici", "Ağrı", "ağrı", "ortadan kaldırır"]
# Ürüne özel N11 kategorisi (N11 genel eşleşmeyi reddettiyse)
BARKOD_KATEGORI = {
    "TYBU02GP541N55MP33": (1090102, "Sağlık Ürünleri > Tek Kullanımlık Ürünler"),
}
# Ürüne özel düzeltmeler (kullanıcı kararı): başlık eki, ek özellik, marka
BARKOD_DUZELTME = {
    "8697354128906": {"baslik_ek": "Klinik Model", "ozellik": {"Seçenek": "Klinik Model"}},
    "TYBU02GP541N55MP33": {"marka": "MEDIKALONE"},
    # Rakip kataloğuna bağlanmasın diye N11'de ayrı kimlik ve ayırt edici başlık
    "2541412325": {"stok_kodu": "MDKMOBILLAVABO", "grup": "MDKMOBILLAVABO",
                   "baslik": "MEDIKALONE Seyyar Lavabo Mobil Taşınabilir Dolaplı Şarjlı Pompalı Tekerlekli "
                             "Yeni Yönetmeliğe Uygun"},  # kullanıcının seçtiği SEO başlığı
}

# Barkodu N11'e gönderilmeyecek ürünler: N11 barkodla başka firmanın kataloğuna bağlıyordu
# (2541412325 rakip Bubizde kataloğuna bağlandı, kullanıcı kararıyla silinip yeniden açıldı)
BARKODSUZ_GONDER = {"2541412325"}

FIYAT_FARKI = 15  # %
BASLIK_SINIR = 100  # N11 başlık karakter sınırı (aşılırsa uyarı)


def baslik_temizle(baslik):
    for ifade in YASAK_IFADELER:
        baslik = baslik.replace(ifade, "")
    return " ".join(baslik.split())


def aciklama_temizle(metin):
    """Yasak kelime geçen cümleyi/maddeyi açıklamadan tamamen çıkarır."""
    import re
    kelimeler = "|".join(sorted({r"\s+".join(re.escape(k) for k in i.lower().split())
                                 for i in YASAK_IFADELER}))
    desen = re.compile(rf"[^;.!?<>\n]*\b(?:{kelimeler})\w*[^;.!?<>\n]*[;.!?]*", re.IGNORECASE)
    return desen.sub("", metin or "")


def kur():
    with db.baglan() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS n11_taslak(
            barkod TEXT PRIMARY KEY, veri TEXT, durum TEXT, mesaj TEXT, guncelleme TEXT)""")


_ozellik_onbellek = {}


def kategori_ozellikleri(kat_id):
    if kat_id not in _ozellik_onbellek:
        d = istek("GET", f"{N11.BASE}/cdn/category/{kat_id}/attribute", headers=N11()._h())
        _ozellik_onbellek[kat_id] = d.get("categoryAttributes", [])
    return _ozellik_onbellek[kat_id]


def _ozellik_doldur(kat_id, marka, ty_ozellik):
    """Zorunlu N11 özelliklerini Trendyol bilgileriyle doldurmaya çalışır.

    Döner: (dolu_listesi, eksik_listesi)
      dolu:  [{id, ad, valueId?, customValue?, gorunen}]
      eksik: [{id, ad, secenekler:[{id, value}]}]
    """
    dolu, eksik = [], []
    kaynak = {"Marka": marka, **ty_ozellik}
    for a in kategori_ozellikleri(kat_id):
        ad = a.get("attributeName", "")
        degerler = a.get("attributeValues") or []
        istenen = (kaynak.get(ad) or "").strip()
        if not a.get("isMandatory"):
            # Zorunlu değil ama ürünü ayırt eden bilgiler (renk, beden) varsa ekle
            if ad not in ("Renk", "Beden", "Seçenek") or not istenen:
                continue
            eslesen = next((v for v in degerler if v.get("value", "").strip().lower() == istenen.lower()), None)
            if eslesen:
                dolu.append({"id": a["attributeId"], "ad": ad, "valueId": eslesen["id"], "gorunen": eslesen["value"]})
            elif a.get("isCustomValue"):
                dolu.append({"id": a["attributeId"], "ad": ad, "customValue": istenen, "gorunen": istenen})
            continue
        eslesen = next((v for v in degerler if v.get("value", "").strip().lower() == istenen.lower()), None) \
            if istenen else None
        if eslesen:
            dolu.append({"id": a["attributeId"], "ad": ad, "valueId": eslesen["id"], "gorunen": eslesen["value"]})
        elif istenen and a.get("isCustomValue"):
            dolu.append({"id": a["attributeId"], "ad": ad, "customValue": istenen, "gorunen": istenen})
        else:
            eksik.append({"id": a["attributeId"], "ad": ad, "istenen": istenen,
                          "secenekler": [{"id": v["id"], "value": v["value"]} for v in degerler]})
    return dolu, eksik


def taslaklari_hazirla():
    """Trendyol'daki aktif ürünlerden N11 taslakları üretir. Hiçbir şey göndermez."""
    kur()
    ty = Trendyol()
    sayfa = istek("GET", f"{ty.BASE}/product/sellers/{ty.sid}/products/approved",
                  headers=ty._h(), params={"size": 100})
    sayi = atlanan = 0
    with db.baglan() as c:
        for p in sayfa.get("content", []):
            kat_ty = (p.get("category") or {}).get("name", "")
            if kat_ty in HARIC_KATEGORI:
                atlanan += 1
                continue
            baslik = baslik_temizle(p.get("title", ""))
            kat = next((k for kelime, k in BASLIK_KATEGORI.items() if kelime in baslik.lower()), None) \
                or KATEGORI.get(kat_ty)
            ty_ozellik = {a.get("attributeName"): a.get("attributeValue") for a in (p.get("attributes") or [])}
            for v in p.get("variants", []):
                if v.get("archived"):
                    continue
                kat = BARKOD_KATEGORI.get(v.get("barcode"), kat)
                duzeltme = BARKOD_DUZELTME.get(v.get("barcode"), {})
                ty_ozellik_v = {**(KATEGORI_VARSAYILAN.get(kat[0], {}) if kat else {}),
                                **ty_ozellik, **{a.get("attributeName"): a.get("attributeValue")
                                                 for a in (v.get("attributes") or [])},
                                **duzeltme.get("ozellik", {})}
                # N11 renkleri ayrı ürün sayıyor: başlığa ve ürün grubuna rengi ekle
                renk = (ty_ozellik_v.get("Renk") or "").strip()
                v_baslik, v_grup = baslik, p.get("productMainId", "")
                if renk and renk.lower() not in baslik.lower():
                    v_baslik = f"{baslik} - {renk}"
                    v_grup = f"{v_grup}-{renk}" if v_grup else ""
                if " " in v_grup:  # boşluklu grup kodlarını N11 reddedebiliyor; barkodu kullan
                    v_grup = v.get("barcode", "")
                if duzeltme.get("baslik_ek"):
                    v_baslik = f"{v_baslik} - {duzeltme['baslik_ek']}"
                v_baslik = duzeltme.get("baslik") or v_baslik
                v_grup = duzeltme.get("grup") or v_grup
                fiyat = round(float((v.get("price") or {}).get("salePrice") or 0) * (1 + FIYAT_FARKI / 100), 2)
                marka = duzeltme.get("marka") or (p.get("brand") or {}).get("name", "")
                uyarilar = []
                if kat:
                    dolu, eksik = _ozellik_doldur(kat[0], marka, ty_ozellik_v)
                else:
                    dolu, eksik = [], []
                    uyarilar.append(f"N11 kategorisi bulunamadı (Trendyol: {kat_ty})")
                if len(v_baslik) > BASLIK_SINIR:
                    uyarilar.append(f"Başlık {len(v_baslik)} karakter, N11 sınırı {BASLIK_SINIR}")
                if marka.strip().lower() != "medikalone":
                    uyarilar.append(f"Marka '{marka}': N11 bu marka için yetki belgesi isteyebilir")
                taslak = {
                    "baslik": v_baslik,
                    "aciklama": aciklama_temizle(p.get("description", "")),
                    "kategori_id": kat[0] if kat else None,
                    "kategori_ad": kat[1] if kat else "",
                    "trendyol_kategori": kat_ty,
                    "marka": marka,
                    "productMainId": v_grup,
                    "stokKodu": duzeltme.get("stok_kodu") or v.get("stockCode") or v.get("barcode"),
                    "barkod": v.get("barcode"),
                    "trendyol_fiyat": (v.get("price") or {}).get("salePrice"),
                    "fiyat": fiyat,
                    "stok": 0,
                    "kdv": v.get("vatRate") or 20,
                    "hazirlik": HAZIRLIK_GUNU.get(kat[0], VARSAYILAN_HAZIRLIK) if kat else VARSAYILAN_HAZIRLIK,
                    "gorseller": [g.get("url") for g in (p.get("images") or []) if g.get("url")][:12],
                    "ozellikler": dolu,
                    "eksik": eksik,
                    "uyarilar": uyarilar,
                }
                eski = c.execute("SELECT durum FROM n11_taslak WHERE barkod=?", (v["barcode"],)).fetchone()
                if eski and eski["durum"] in ("gonderildi", "yayinda"):
                    continue  # gönderilmiş/yayındaki taslağın üstüne yazma (hatalılar yenilenir)
                c.execute("INSERT INTO n11_taslak VALUES(?,?,?,?,?) ON CONFLICT(barkod) DO UPDATE SET "
                          "veri=excluded.veri, durum=excluded.durum, mesaj=excluded.mesaj, "
                          "guncelleme=excluded.guncelleme",
                          (v["barcode"], json.dumps(taslak, ensure_ascii=False),
                           "eksik" if (eksik or not kat) else "hazir", "", db.simdi()))
                sayi += 1
    db.kayit_ekle("n11", "ilan taslağı", f"{sayi} taslak hazırlandı, {atlanan} elektronik ürün atlandı")
    return sayi, atlanan


def taslaklar():
    kur()
    with db.baglan() as c:
        rows = c.execute("SELECT * FROM n11_taslak ORDER BY barkod").fetchall()
    return [{"barkod": r["barkod"], "durum": r["durum"], "mesaj": r["mesaj"], **json.loads(r["veri"])}
            for r in rows]


def eksik_doldur(barkod, ozellik_id, deger_id):
    """Panelden seçilen değerle eksik zorunlu özelliği tamamlar."""
    with db.baglan() as c:
        r = c.execute("SELECT veri FROM n11_taslak WHERE barkod=?", (barkod,)).fetchone()
        t = json.loads(r["veri"])
        for e in list(t["eksik"]):
            if e["id"] == ozellik_id:
                secim = next(s for s in e["secenekler"] if s["id"] == deger_id)
                t["ozellikler"].append({"id": e["id"], "ad": e["ad"], "valueId": secim["id"],
                                        "gorunen": secim["value"]})
                t["eksik"].remove(e)
        durum = "eksik" if t["eksik"] or not t["kategori_id"] else "hazir"
        c.execute("UPDATE n11_taslak SET veri=?, durum=?, guncelleme=? WHERE barkod=?",
                  (json.dumps(t, ensure_ascii=False), durum, db.simdi(), barkod))


def _n11_sku(t, sablon):
    hazirlik = t.get("hazirlik", VARSAYILAN_HAZIRLIK)
    return {
        "title": t["baslik"][:BASLIK_SINIR],
        "description": t["aciklama"],
        "categoryId": t["kategori_id"],
        "currencyType": "TL",
        "productMainId": t["productMainId"] or t["stokKodu"],
        "preparingDay": hazirlik,
        "shipmentTemplate": sablon,
        "maxPurchaseQuantity": 100,
        "stockCode": t["stokKodu"],
        "barcode": None if t["barkod"] in BARKODSUZ_GONDER else t["barkod"],
        "catalogId": None,
        "quantity": 0,
        "images": [{"url": u, "order": i + 1} for i, u in enumerate(t["gorseller"])],
        "attributes": [{"id": o["id"], **({"valueId": o["valueId"]} if "valueId" in o
                                          else {"customValue": o["customValue"]})}
                       for o in t["ozellikler"]],
        "salePrice": t["fiyat"],
        "listPrice": t["fiyat"],
        "vatRate": t["kdv"],
    }


def gonderim_paketi(barkodlar):
    sablon = _env("N11_TESLIMAT_SABLONU")
    secili = [t for t in taslaklar() if t["barkod"] in barkodlar and t["durum"] == "hazir"]
    return {"payload": {"integrator": _env("N11_ENTEGRATOR") or "KendiSistemim",
                        "skus": [_n11_sku(t, sablon) for t in secili]}}


def gonder(barkodlar, canli):
    """Seçilen hazır taslakları N11'e yollar. TEST modunda sadece paketi döner."""
    if not _env("N11_TESLIMAT_SABLONU"):
        raise PazarHatasi("N11 teslimat şablonu adı girilmemiş (.env: N11_TESLIMAT_SABLONU).")
    paket = gonderim_paketi(barkodlar)
    if not paket["payload"]["skus"]:
        raise PazarHatasi("Gönderilecek hazır taslak yok.")
    if not canli:
        db.kayit_ekle("n11", "ilan gönderme", f"TEST MODU: {len(paket['payload']['skus'])} ilan gönderilmedi")
        return "TEST MODU: gönderilmedi", paket
    d = istek("POST", f"{N11.BASE}/ms/product/tasks/product-create", headers=N11()._h(), json=paket)
    gorev = d.get("id") or d.get("taskId") if isinstance(d, dict) else d
    with db.baglan() as c:
        for s in paket["payload"]["skus"]:
            c.execute("UPDATE n11_taslak SET durum='gonderildi', mesaj=?, guncelleme=? WHERE barkod=?",
                      (f"Görev no: {gorev}", db.simdi(), s["barcode"]))
    db.kayit_ekle("n11", "ilan gönderme", f"{len(paket['payload']['skus'])} ilan gönderildi. Görev: {gorev}")
    return f"Gönderildi. Görev no: {gorev}", paket


def gorev_kontrol(gorev):
    """N11 görev sonucunu okur, taslak durumlarını günceller. Döner: {barkod: (durum, sebep)}"""
    d = istek("POST", f"{N11.BASE}/ms/product/task-details/page-query", headers=N11()._h(),
              json={"taskId": int(gorev), "pageable": {"page": 0, "size": 1000}})
    sonuc = {}
    with db.baglan() as c:
        if str(d.get("status", "")).upper() != "PROCESSED":
            return {}  # N11 hâlâ işliyor; sonra tekrar bakılır
        for s in (d.get("skus") or {}).get("content", []):
            if not s.get("itemCode"):
                continue
            kod = str(s.get("itemCode"))
            durum_n11 = str(s.get("status", "")).upper()
            sebep = "; ".join(s.get("reasons") or [])
            if durum_n11 in ("SUCCESS", "COMPLETED", "PROCESSED"):
                durum = "yayinda"
            elif durum_n11 == "FAIL":
                durum = "hata"
            else:
                durum = "gonderildi"
            # barkod = stok kodu olabilir; ikisine de bak
            c.execute("UPDATE n11_taslak SET durum=?, mesaj=?, guncelleme=? "
                      "WHERE barkod=? OR json_extract(veri,'$.stokKodu')=?",
                      (durum, f"N11: {durum_n11}. {sebep}".strip(), db.simdi(), kod, kod))
            sonuc[kod] = (durum, sebep)
    return sonuc
