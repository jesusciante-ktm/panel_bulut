"""Veritabanı. TURSO_DATABASE_URL + TURSO_AUTH_TOKEN varsa bulutta (Turso), yoksa yerel veri.db (SQLite)."""
import json
import os
import sqlite3
import threading
import time
from datetime import datetime
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent.parent / "veri.db"

_YER = threading.local()  # her oturumun (iş parçacığının) kendi yetkisi


def salt_okunur(acik=True):
    """True ise bu oturumda hiçbir yazma yapılamaz (yalnızca görüntüleme hesabı)."""
    _YER.ro = bool(acik)


def _yazma_engeli():
    if getattr(_YER, "ro", False):
        raise PermissionError("Bu hesap yalnızca görüntüleme yetkisine sahip, değişiklik yapamaz.")


def bulut_mu():
    return bool(os.getenv("TURSO_DATABASE_URL") and os.getenv("TURSO_AUTH_TOKEN"))


class _Satir(tuple):
    """sqlite3.Row gibi: r["ad"] ve r[0] ikisi de çalışır, dict(r) de."""
    def __new__(cls, degerler, adlar):
        o = super().__new__(cls, degerler)
        o._adlar = list(adlar)
        return o

    def __getitem__(self, k):
        if isinstance(k, str):
            return tuple.__getitem__(self, self._adlar.index(k))
        return tuple.__getitem__(self, k)

    def keys(self):
        return list(self._adlar)


_ONBELLEK = {}      # (sql, parametreler) -> (zaman, satırlar, sütun bilgisi); yazma olunca silinir
_ONBELLEK_SN = 20   # saniye: aynı okuma sorgusu bu süre içinde buluta tekrar gitmez


class _Imlec:
    def __init__(self, bulut):
        self._k = bulut
        self._c = None
        self._satirlar = []
        self._desc = None
        self._i = 0
        self._rc = -1

    def _calistir(self, sql, params):
        try:
            self._c = self._k._b.cursor()
            self._c.execute(sql, params)
        except ValueError as e:
            if not self._k.kopmus_mu(e):
                raise
            self._k.yeniden_baglan()  # boşta kalan bağlantı kopmuş: yeniden bağlanıp bir kez daha dene
            self._c = self._k._b.cursor()
            self._c.execute(sql, params)

    def execute(self, sql, params=()):
        params = tuple(params)
        okuma = sql.lstrip().upper().startswith(("SELECT", "WITH"))
        self._i = 0
        if okuma:
            anahtar = (sql, params)
            kayit = _ONBELLEK.get(anahtar)
            if kayit and time.time() - kayit[0] < _ONBELLEK_SN:
                self._satirlar, self._desc = kayit[1], kayit[2]
                return self
            self._calistir(sql, params)
            self._satirlar = self._c.fetchall()
            self._desc = self._c.description
            _ONBELLEK[anahtar] = (time.time(), self._satirlar, self._desc)
        elif sql.lstrip().upper().startswith("PRAGMA"):  # sadece bilgi okur: satırlar dönmeli, önbelleğe alınmaz
            self._calistir(sql, params)
            self._satirlar = self._c.fetchall()
            self._desc = self._c.description
        else:
            _yazma_engeli()
            self._calistir(sql, params)
            self._satirlar, self._desc = [], getattr(self._c, "description", None)
            self._rc = getattr(self._c, "rowcount", -1)
            self._k._kirli = True
            _ONBELLEK.clear()
        return self

    @property
    def description(self):
        return self._desc

    @property
    def rowcount(self):
        return self._rc

    def _adlar(self):
        return [d[0] for d in (self._desc or [])]

    def fetchone(self):
        if self._i >= len(self._satirlar):
            return None
        r = self._satirlar[self._i]
        self._i += 1
        return _Satir(r, self._adlar())

    def fetchall(self):
        a = self._adlar()
        r = self._satirlar[self._i:]
        self._i = len(self._satirlar)
        return [_Satir(x, a) for x in r]

    def fetchmany(self, n=1):
        a = self._adlar()
        r = self._satirlar[self._i:self._i + n]
        self._i += len(r)
        return [_Satir(x, a) for x in r]

    def __iter__(self):
        return iter(self.fetchall())

    def close(self):  # pandas sorgu sonunda çağırır
        pass

class _Bulut:
    """sqlite3 bağlantısı gibi davranan Turso bağlantısı (with bloğu sonunda kaydeder)."""
    def __init__(self):
        self._kirli = False  # kaydedilmemiş yazma var mı (varsa kopan bağlantı yeniden denenmez)
        self.yeniden_baglan()

    def yeniden_baglan(self):
        import libsql
        self._b = libsql.connect(os.environ["TURSO_DATABASE_URL"], auth_token=os.environ["TURSO_AUTH_TOKEN"])

    def kopmus_mu(self, hata):
        m = str(hata).lower()
        return not self._kirli and ("connection closed" in m or "http error" in m or "stream" in m)

    def cursor(self):
        return _Imlec(self)

    def execute(self, sql, params=()):
        return self.cursor().execute(sql, params)

    def executescript(self, sql):
        _yazma_engeli()
        try:
            self._b.executescript(sql)
        except ValueError as e:
            if not self.kopmus_mu(e):
                raise
            self.yeniden_baglan()
            self._b.executescript(sql)
        self._kirli = True
        _ONBELLEK.clear()

    def __enter__(self):
        return self

    def __exit__(self, tip, deger, iz):
        if self._kirli:
            if tip is None:
                self._b.commit()
            else:
                self._b.rollback()
            _ONBELLEK.clear()
        self._kirli = False
        return False


def baglan():
    if bulut_mu():
        return _Bulut()
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    if getattr(_YER, "ro", False):
        c.execute("PRAGMA query_only=ON")  # yerel dosyada da yazmayı kapat
    return c


_KURULDU = False  # tablolar süreç başına bir kez kurulur


def kur():
    global _KURULDU
    if _KURULDU:
        return
    with baglan() as c:
        c.executescript(
            """
            CREATE TABLE IF NOT EXISTS urunler(
                sku TEXT PRIMARY KEY, ad TEXT, stok INTEGER DEFAULT 0,
                fiyat REAL DEFAULT 0, guncelleme TEXT);
            -- sku: ana (merkezi) stok kodu, pazar_sku: pazaryerindeki stok kodu
            CREATE TABLE IF NOT EXISTS eslesme(
                pazar TEXT, sku TEXT, pazar_ref TEXT, ad TEXT,
                pazar_stok INTEGER, pazar_fiyat REAL, pazar_sku TEXT,
                PRIMARY KEY(pazar, sku));
            -- Elle yapılan eşleştirmeler: pazaryerindeki kod -> ana kod
            CREATE TABLE IF NOT EXISTS baglanti(
                pazar TEXT, pazar_sku TEXT, ana_sku TEXT,
                PRIMARY KEY(pazar, pazar_sku));
            CREATE TABLE IF NOT EXISTS siparisler(
                pazar TEXT, paket_id TEXT, siparis_no TEXT, tarih TEXT,
                musteri TEXT, durum TEXT, tutar REAL, satirlar TEXT,
                stok_dusuldu INTEGER DEFAULT 0,
                PRIMARY KEY(pazar, paket_id));
            CREATE TABLE IF NOT EXISTS ayarlar(anahtar TEXT PRIMARY KEY, deger TEXT);
            CREATE TABLE IF NOT EXISTS kayit(zaman TEXT, pazar TEXT, islem TEXT, mesaj TEXT);
            """
        )
        kolonlar = [r["name"] for r in c.execute("PRAGMA table_info(eslesme)")]
        if "pazar_sku" not in kolonlar:  # eski veritabanını güncelle
            c.execute("ALTER TABLE eslesme ADD COLUMN pazar_sku TEXT")
            c.execute("UPDATE eslesme SET pazar_sku = sku")
    _KURULDU = True


def simdi():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def ayar_al(anahtar, varsayilan=None):
    with baglan() as c:
        r = c.execute("SELECT deger FROM ayarlar WHERE anahtar=?", (anahtar,)).fetchone()
    return json.loads(r["deger"]) if r else varsayilan


def ayar_yaz(anahtar, deger):
    with baglan() as c:
        c.execute(
            "INSERT INTO ayarlar(anahtar, deger) VALUES(?, ?) "
            "ON CONFLICT(anahtar) DO UPDATE SET deger=excluded.deger",
            (anahtar, json.dumps(deger)),
        )


def kayit_ekle(pazar, islem, mesaj):
    with baglan() as c:
        c.execute("INSERT INTO kayit VALUES(?,?,?,?)", (simdi(), pazar, islem, str(mesaj)))
