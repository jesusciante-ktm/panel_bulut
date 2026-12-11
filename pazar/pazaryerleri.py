"""Pazaryeri bağlantıları: Trendyol, Hepsiburada, N11.

Her pazaryeri aynı 3 işi yapar:
  - urunleri_getir()        -> ürün, stok, fiyat listesi
  - siparisleri_getir(gun)  -> sipariş listesi
  - stok_fiyat_gonder(...)  -> stok/fiyat günceller

Yeni pazaryeri eklemek için Pazar sınıfından yeni bir sınıf yazıp
TUM_PAZARLAR listesine eklemek yeterli.
"""
import base64
import os
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import datetime

import requests

IPTAL_DURUMLARI = {"cancelled", "iptal", "unsupplied", "returned", "rejected", "cancel"}


class PazarHatasi(Exception):
    pass


@dataclass
class Urun:
    sku: str
    ad: str
    stok: int
    fiyat: float
    ref: str  # pazaryerinin kendi ürün kimliği (barkod, HB SKU vb.)


@dataclass
class Siparis:
    paket_id: str
    siparis_no: str
    tarih: str
    musteri: str
    durum: str
    tutar: float
    satirlar: list = field(default_factory=list)  # [{sku, ad, adet, fiyat}]

    @property
    def iptal(self):
        return (self.durum or "").strip().lower() in IPTAL_DURUMLARI


def _env(ad):
    return (os.getenv(ad) or "").strip()


def _basic(kullanici, sifre):
    return "Basic " + base64.b64encode(f"{kullanici}:{sifre}".encode()).decode()


def _sayi(x, tip=float):
    try:
        return tip(x or 0)
    except (TypeError, ValueError):
        return tip(0)


def _ms_tarih(ms):
    try:
        return datetime.fromtimestamp(int(ms) / 1000).strftime("%Y-%m-%d %H:%M")
    except (TypeError, ValueError, OSError):
        return str(ms or "")


def istek(method, url, **kw):
    try:
        r = requests.request(method, url, timeout=40, **kw)
    except requests.RequestException as e:
        raise PazarHatasi(f"Bağlantı kurulamadı: {e}") from e
    if r.status_code in (401, 403):
        raise PazarHatasi(f"Yetki hatası ({r.status_code}). API bilgilerini kontrol et.")
    if r.status_code == 429:
        raise PazarHatasi("Çok fazla istek (429). Biraz bekleyip tekrar dene.")
    if r.status_code >= 400:
        raise PazarHatasi(f"Hata {r.status_code}: {r.text[:300]}")
    if not r.content:
        return {}
    try:
        return r.json()
    except ValueError:
        return r.text


class Pazar:
    kod = ""
    ad = ""
    gerekli = []  # .env içinde dolu olması gereken alanlar

    def eksikler(self):
        return [a for a in self.gerekli if not _env(a)]

    def hazir(self):
        return not self.eksikler()

    def urunleri_getir(self):
        raise NotImplementedError

    def siparisleri_getir(self, gun=7):
        raise NotImplementedError

    def stok_fiyat_gonder(self, kalemler):
        """kalemler: [{sku, ref, stok, fiyat, fiyat_degisti}]"""
        raise NotImplementedError


# ---------------------------------------------------------------- Trendyol
class Trendyol(Pazar):
    kod = "trendyol"
    ad = "Trendyol"
    gerekli = ["TRENDYOL_SATICI_ID", "TRENDYOL_API_KEY", "TRENDYOL_API_SECRET"]
    BASE = "https://apigw.trendyol.com/integration"

    def _h(self):
        sid = _env("TRENDYOL_SATICI_ID")
        return {
            "Authorization": _basic(_env("TRENDYOL_API_KEY"), _env("TRENDYOL_API_SECRET")),
            "User-Agent": f"{sid} - SelfIntegration",
            "Content-Type": "application/json",
        }

    @property
    def sid(self):
        return _env("TRENDYOL_SATICI_ID")

    def urunleri_getir(self):
        # Product v2: onaylı ürünler, her ürünün altında varyantlar (barkodlar) var.
        out, token = [], None
        for _ in range(2000):
            params = {"size": 100}
            if token:
                params["nextPageToken"] = token
            d = istek("GET", f"{self.BASE}/product/sellers/{self.sid}/products/approved",
                      headers=self._h(), params=params)
            icerik = d.get("content", [])
            for p in icerik:
                for v in p.get("variants", []):
                    if v.get("archived"):
                        continue
                    ad = p.get("title", "") or ""
                    renk = next((a.get("attributeValue") for a in (v.get("attributes") or []) +
                                 (p.get("attributes") or []) if a.get("attributeName") == "Renk"), None)
                    if renk and renk.lower() not in ad.lower():
                        ad = f"{ad} - {renk}"
                    out.append(Urun(
                        sku=str(v.get("stockCode") or v.get("barcode") or ""),
                        ad=ad,
                        stok=_sayi((v.get("stock") or {}).get("quantity"), int),
                        fiyat=_sayi((v.get("price") or {}).get("salePrice")),
                        ref=str(v.get("barcode") or ""),
                    ))
            token = d.get("nextPageToken")
            if not icerik or not token:
                break
        return out

    def siparisleri_getir(self, gun=7):
        gun = min(gun, 14)  # Trendyol en fazla 2 haftalık aralık kabul ediyor
        bitis = int(time.time() * 1000)
        baslangic = bitis - gun * 86_400_000
        out, sayfa = [], 0
        while True:
            d = istek("GET", f"{self.BASE}/order/sellers/{self.sid}/orders", headers=self._h(), params={
                "startDate": baslangic, "endDate": bitis, "page": sayfa, "size": 200,
                "orderByField": "PackageLastModifiedDate", "orderByDirection": "DESC",
            })
            for o in d.get("content", []):
                satirlar = [{
                    "sku": str(l.get("merchantSku") or l.get("barcode") or ""),
                    "ad": l.get("productName", ""),
                    "adet": _sayi(l.get("quantity"), int),
                    "fiyat": _sayi(l.get("price")),
                } for l in o.get("lines", [])]
                out.append(Siparis(
                    paket_id=str(o.get("id") or o.get("shipmentPackageId") or o.get("orderNumber")),
                    siparis_no=str(o.get("orderNumber", "")),
                    tarih=_ms_tarih(o.get("orderDate")),
                    musteri=f"{o.get('customerFirstName', '')} {o.get('customerLastName', '')}".strip(),
                    durum=str(o.get("status") or o.get("shipmentPackageStatus") or ""),
                    tutar=_sayi(o.get("totalPrice")),
                    satirlar=satirlar,
                ))
            sayfa += 1
            if sayfa >= _sayi(d.get("totalPages"), int) or sayfa > 100:
                return out

    def stok_fiyat_gonder(self, kalemler):
        sonuc = []
        for i in range(0, len(kalemler), 1000):
            items = []
            for k in kalemler[i:i + 1000]:
                it = {"barcode": k["ref"], "quantity": int(k["stok"])}
                if k.get("fiyat_degisti"):
                    it["salePrice"] = round(k["fiyat"], 2)
                    it["listPrice"] = round(k["fiyat"], 2)
                items.append(it)
            d = istek("POST", f"{self.BASE}/inventory/sellers/{self.sid}/products/price-and-inventory",
                      headers=self._h(), json={"items": items})
            sonuc.append(str(d.get("batchRequestId", d) if isinstance(d, dict) else d))
        return "Gönderildi. İşlem no: " + ", ".join(sonuc)


# ------------------------------------------------------------- Hepsiburada
class Hepsiburada(Pazar):
    kod = "hepsiburada"
    ad = "Hepsiburada"
    gerekli = ["HB_MERCHANT_ID", "HB_KULLANICI_ADI", "HB_SECRET_KEY"]
    SIPARIS = "https://oms-external.hepsiburada.com"
    LISTE = "https://listing-external.hepsiburada.com"
    KATALOG = "https://mpop.hepsiburada.com"

    @property
    def mid(self):
        return _env("HB_MERCHANT_ID")

    def _h(self):
        return {
            "Authorization": _basic(self.mid, _env("HB_SECRET_KEY")),
            "User-Agent": _env("HB_KULLANICI_ADI"),
            "Accept": "application/json",
            "Content-Type": "application/json",
        }

    def _adlar(self):
        """Listeleme servisi ürün adı vermiyor; adları katalog servisinden alır."""
        adlar, sayfa = {}, 0
        try:
            while sayfa < 200:
                d = istek("GET", f"{self.KATALOG}/product/api/products/all-products-of-merchant/{self.mid}",
                          headers=self._h(), params={"page": sayfa, "size": 100})
                veri = d.get("data", []) if isinstance(d, dict) else []
                for x in veri:
                    adlar[str(x.get("hbSku") or "")] = x.get("productName", "") or ""
                if len(veri) < 100:
                    break
                sayfa += 1
        except PazarHatasi:
            pass  # adlar gelmezse de ürünler çalışsın
        return adlar

    def urunleri_getir(self):
        adlar = self._adlar()
        out, offset = [], 0
        while True:
            d = istek("GET", f"{self.LISTE}/listings/merchantid/{self.mid}",
                      headers=self._h(), params={"offset": offset, "limit": 1000})
            liste = d.get("listings", []) if isinstance(d, dict) else []
            for p in liste:
                out.append(Urun(
                    sku=str(p.get("merchantSku") or p.get("hepsiburadaSku") or ""),
                    ad=adlar.get(str(p.get("hepsiburadaSku") or ""), ""),
                    stok=_sayi(p.get("availableStock"), int),
                    fiyat=_sayi(p.get("price")),
                    ref=str(p.get("hepsiburadaSku") or ""),
                ))
            offset += 1000
            if not liste or offset >= _sayi(d.get("totalCount"), int) or offset > 200_000:
                return out

    def siparisleri_getir(self, gun=7):
        # Not: Bu uç nokta paketlenmeyi bekleyen (ödemesi tamamlanmış) siparişleri döner.
        satirlar_hepsi, offset = [], 0
        while True:
            d = istek("GET", f"{self.SIPARIS}/orders/merchantid/{self.mid}",
                      headers=self._h(), params={"offset": offset, "limit": 100})
            items = d.get("items", []) if isinstance(d, dict) else (d or [])
            satirlar_hepsi.extend(items)
            offset += 100
            if len(items) < 100 or offset > 10_000:
                break
        gruplar = OrderedDict()
        for it in satirlar_hepsi:
            no = str(it.get("orderNumber") or it.get("id"))
            tp = it.get("totalPrice")
            tutar = _sayi(tp.get("amount") if isinstance(tp, dict) else tp)
            s = gruplar.get(no)
            if not s:
                s = gruplar[no] = Siparis(
                    paket_id=no, siparis_no=no, tarih=str(it.get("orderDate", ""))[:16].replace("T", " "),
                    musteri=it.get("customerName", "") or "", durum=str(it.get("status", "") or ""),
                    tutar=0.0, satirlar=[])
            s.tutar += tutar
            s.satirlar.append({
                "sku": str(it.get("merchantSku") or it.get("hepsiburadaSku") or ""),
                "ad": it.get("productName", "") or "",
                "adet": _sayi(it.get("quantity"), int),
                "fiyat": tutar,
            })
        return list(gruplar.values())

    def stok_fiyat_gonder(self, kalemler):
        stok = [{"hepsiburadaSku": k["ref"], "merchantSku": k["sku"], "availableStock": int(k["stok"])}
                for k in kalemler]
        fiyat = [{"hepsiburadaSku": k["ref"], "merchantSku": k["sku"], "price": round(k["fiyat"], 2)}
                 for k in kalemler if k.get("fiyat_degisti")]
        mesaj = []
        if stok:
            d = istek("POST", f"{self.LISTE}/listings/merchantid/{self.mid}/stock-uploads",
                      headers=self._h(), json=stok)
            mesaj.append(f"stok: {d.get('id', d) if isinstance(d, dict) else d}")
        if fiyat:
            d = istek("POST", f"{self.LISTE}/listings/merchantid/{self.mid}/price-uploads",
                      headers=self._h(), json=fiyat)
            mesaj.append(f"fiyat: {d.get('id', d) if isinstance(d, dict) else d}")
        return "Gönderildi. " + "; ".join(mesaj)


# --------------------------------------------------------------------- N11
class N11(Pazar):
    kod = "n11"
    ad = "N11"
    gerekli = ["N11_APP_KEY", "N11_APP_SECRET"]
    BASE = "https://api.n11.com"

    def _h(self):
        return {"appkey": _env("N11_APP_KEY"), "appsecret": _env("N11_APP_SECRET"),
                "Content-Type": "application/json"}

    def urunleri_getir(self):
        out, sayfa = [], 0
        while True:
            d = istek("GET", f"{self.BASE}/ms/product-query", headers=self._h(),
                      params={"page": sayfa, "size": 100})
            for p in d.get("content", []):
                out.append(Urun(
                    sku=str(p.get("stockCode") or ""),
                    ad=p.get("title", "") or "",
                    stok=_sayi(p.get("quantity"), int),
                    fiyat=_sayi(p.get("salePrice")),
                    ref=str(p.get("n11ProductId") or p.get("stockCode") or ""),
                ))
            sayfa += 1
            if sayfa >= _sayi(d.get("totalPages"), int) or sayfa > 2000:
                return out

    def siparisleri_getir(self, gun=7):
        bitis = int(time.time() * 1000)
        baslangic = bitis - gun * 86_400_000
        out, sayfa = [], 0
        while True:
            d = istek("GET", f"{self.BASE}/rest/delivery/v1/shipmentPackages", headers=self._h(), params={
                "startDate": baslangic, "endDate": bitis, "page": sayfa, "size": 100})
            for o in d.get("content", []):
                satirlar = [{
                    "sku": str(l.get("stockCode") or ""),
                    "ad": l.get("productName", "") or "",
                    "adet": _sayi(l.get("quantity"), int),
                    "fiyat": _sayi(l.get("price")),
                } for l in o.get("lines", [])]
                out.append(Siparis(
                    paket_id=str(o.get("id") or o.get("orderNumber")),
                    siparis_no=str(o.get("orderNumber", "")),
                    tarih=_ms_tarih(o.get("packageHistories", [{}])[0].get("createdDate")
                                    if o.get("packageHistories") else o.get("lastModifiedDate")),
                    musteri=o.get("customerfullName", "") or "",
                    durum=str(o.get("shipmentPackageStatus", "") or ""),
                    tutar=_sayi(o.get("totalAmount")) or sum(s["fiyat"] * s["adet"] for s in satirlar),
                    satirlar=satirlar,
                ))
            sayfa += 1
            if sayfa >= _sayi(d.get("totalPages"), int) or sayfa > 100:
                return out

    def stok_fiyat_gonder(self, kalemler):
        skus = [{"stockCode": k["sku"], "quantity": int(k["stok"]), "salePrice": round(k["fiyat"], 2),
                 "listPrice": round(k["fiyat"], 2), "currencyType": "TL"} for k in kalemler]
        d = istek("POST", f"{self.BASE}/ms/product/tasks/price-stock-update", headers=self._h(),
                  json={"payload": {"integrator": _env("N11_ENTEGRATOR") or "KendiSistemim", "skus": skus}})
        return f"Gönderildi. {d.get('id', d) if isinstance(d, dict) else d}"


TUM_PAZARLAR = [Trendyol, Hepsiburada, N11]


def pazarlar():
    return [P() for P in TUM_PAZARLAR]


def pazar_bul(kod):
    for p in pazarlar():
        if p.kod == kod:
            return p
    raise KeyError(kod)
