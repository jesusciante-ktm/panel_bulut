"""Pazaryeri Paneli — tek yerden Trendyol, Hepsiburada, N11 yönetimi."""
import json
from pathlib import Path

import pandas as pd
import streamlit as st
from dotenv import load_dotenv

KLASOR = Path(__file__).resolve().parent
load_dotenv(KLASOR / ".env", override=True)

from pazar import db, islemler  # noqa: E402
from pazar.pazaryerleri import PazarHatasi, pazarlar  # noqa: E402

db.salt_okunur(False)  # her çalıştırmada sıfırla; izleyici hesabı aşağıda yeniden kapatılır
db.kur()
st.set_page_config(page_title="MEDIKALONE Panel", page_icon=str(KLASOR / "static" / "favicon.png"),
                   layout="wide", initial_sidebar_state="collapsed")


def _telefon_ayarlari():
    """Telefonda ana ekrana eklenince MEDIKALONE simgesi ve tam ekran görünüm."""
    import streamlit.components.v1 as components
    components.html("""<script>
    const h = window.parent.document.head;
    const ekle = (tag, attrs) => {
      const sec = Object.entries(attrs).filter(([k]) => k !== 'content' && k !== 'href')
        .map(([k, v]) => `[${k}="${v}"]`).join('');
      if (h.querySelector(tag + sec)) return;
      const e = window.parent.document.createElement(tag);
      Object.entries(attrs).forEach(([k, v]) => e.setAttribute(k, v)); h.appendChild(e);
    };
    ekle('link', {rel: 'apple-touch-icon', href: '/app/static/icon-180.png'});
    ekle('link', {rel: 'manifest', href: '/app/static/manifest.json'});
    ekle('meta', {name: 'apple-mobile-web-app-capable', content: 'yes'});
    ekle('meta', {name: 'mobile-web-app-capable', content: 'yes'});
    ekle('meta', {name: 'apple-mobile-web-app-title', content: 'MEDIKALONE'});
    ekle('meta', {name: 'apple-mobile-web-app-status-bar-style', content: 'black-translucent'});
    ekle('meta', {name: 'theme-color', content: '#0E1117'});
    </script>""", height=0)
    st.markdown("""<style>
    .block-container {padding-top: 1.2rem; padding-bottom: 3rem; max-width: 1100px;}
    [data-testid="stSidebar"], [data-testid="stSidebarCollapsedControl"] {display: none;}
    iframe[height="0"] {display: none;}
    .ust {display:flex; align-items:center; justify-content:space-between; gap:12px; margin-bottom:.6rem;}
    .ust img {height:46px; background:#fff; border-radius:12px; padding:6px 12px;}
    .rozet {font-size:.8rem; font-weight:600; padding:6px 12px; border-radius:999px; white-space:nowrap;}
    .rozet.test {background:#123d24; color:#7CE3A1;} .rozet.canli {background:#4a1414; color:#FF9C9C;}
    .kart {background:#1A1D24; border:1px solid #2A2F3A; border-radius:16px; padding:16px 18px; margin-bottom:12px;}
    .kart h4 {margin:0 0 4px 0; font-size:1.05rem;} .kart p {margin:0; color:#AAB2C0; font-size:.9rem;}
    .stButton > button, .stDownloadButton > button {border-radius:12px; min-height:46px; font-weight:600;
      transition: transform .12s ease, box-shadow .12s ease;}
    .stButton > button:hover {transform: translateY(-1px); box-shadow: 0 6px 16px rgba(0,0,0,.35);}
    .kart.pz {border-left:4px solid #4F8CFF;} .kart.pz.trendyol {border-left-color:#F27A1A;}
    .kart.pz.hepsiburada {border-left-color:#FF6000;} .kart.pz.n11 {border-left-color:#7B3FE4;}
    .sip {background:#1A1D24; border:1px solid #2A2F3A; border-radius:14px; padding:12px 14px; margin-bottom:10px;}
    .sip b {font-size:1rem;} .sip small {color:#AAB2C0;}
    .etiket {display:inline-block; font-size:.72rem; font-weight:700; padding:2px 9px; border-radius:999px;
      background:#232938; color:#B8C4E0; margin-right:6px;}
    .iyi {color:#7CE3A1;} .kotu {color:#FF9C9C;}
    [data-testid="stDataFrame"] {border-radius:14px; overflow:hidden;}
    [data-testid="stMetric"] {background:#1A1D24; border:1px solid #2A2F3A; border-radius:16px; padding:14px 16px;}
    [data-testid="stPills"] button {min-height:40px; font-size:.95rem;}
    @media (max-width: 640px) {
      .ust img {height:38px;} h1 {font-size:1.6rem !important;}
      [data-testid="stHorizontalBlock"] {flex-wrap: wrap; gap: .6rem;}
      [data-testid="stHorizontalBlock"] > div {min-width: 100% !important;}
      [data-testid="stHorizontalBlock"] > div:has([data-testid="stMetric"]) {min-width: 46% !important; flex: 1 1 46%;}
      [data-testid="stMetricValue"] {font-size: 1.35rem !important;}
    }
    </style>""", unsafe_allow_html=True)


_telefon_ayarlari()


def _giris():
    """Bu bilgisayar dışından (telefon vb.) açılınca şifre ister."""
    import hmac, os
    ip = getattr(st.context, "ip_address", None)
    if ip in (None, "127.0.0.1", "::1") or st.session_state.get("giris_ok"):
        return
    # Kullanıcılar: PANEL_SIFRE (sahibi) + PANEL_KULLANICILAR="ali:sifre1;ayse:sifre2"
    kullanicilar = {}
    if (os.getenv("PANEL_SIFRE") or "").strip():
        kullanicilar["yonetici"] = os.getenv("PANEL_SIFRE").strip()
    for parca in (os.getenv("PANEL_KULLANICILAR") or "").split(";"):
        if ":" in parca:
            ad, s = parca.split(":", 1)
            # "yonetici" adı yalnızca PANEL_SIFRE'ye aittir; listedeki herkes yalnızca görüntüler
            if ad.strip() and s.strip() and ad.strip().lower() != "yonetici":
                kullanicilar[ad.strip().lower()] = s.strip()
    st.image(str(KLASOR / "static" / "logo.png"), width=260)
    st.subheader("Pazaryeri Paneli")
    if not kullanicilar:
        st.error("Panel şifresi ayarlanmamış. Bilgisayarda .env dosyasına PANEL_SIFRE girin.")
        st.stop()
    with st.form("giris"):
        ad = st.text_input("Kullanıcı adı", value="yonetici").strip().lower()
        girilen = st.text_input("Şifre", type="password")
        if st.form_submit_button("Giriş", use_container_width=True):
            dogru = kullanicilar.get(ad, "")
            if dogru and hmac.compare_digest(girilen.encode(), dogru.encode()):
                st.session_state["giris_ok"] = True
                st.session_state["kullanici"] = ad
                st.session_state["rol"] = "yonetici" if ad == "yonetici" else "izleyici"
                db.kayit_ekle("panel", "giriş", f"{ad} giriş yaptı ({ip})")
                st.rerun()
            st.error("Kullanıcı adı veya şifre yanlış.")
    st.stop()


_giris()

# Rol: bu bilgisayardan açan (yerel) ve "yonetici" hesabı her şeyi yapar; diğer hesaplar yalnızca görüntüler.
_ip = getattr(st.context, "ip_address", None)
ROL = st.session_state.get("rol") or ("yonetici" if _ip in (None, "127.0.0.1", "::1") else "izleyici")
if ROL != "yonetici":
    class _Okunur:
        """st'nin kopyası: düğme, anahtar, sayı ve tablo düzenleme kutuları pasif görünür."""
        _PASIF = {"button", "toggle", "checkbox", "number_input", "data_editor", "form_submit_button"}

        def __init__(self, g):
            self._g = g

        def __getattr__(self, ad):
            f = getattr(self._g, ad)
            if ad in self._PASIF and callable(f):
                def pasif(*a, **k):
                    k["disabled"] = True
                    return f(*a, **k)
                return pasif
            if ad == "columns":
                return lambda *a, **k: [_Okunur(x) for x in f(*a, **k)]
            return f

        def __enter__(self):
            return self._g.__enter__()

        def __exit__(self, *a):
            return self._g.__exit__(*a)

    st = _Okunur(st)  # bu satırdan sonra sayfa kodundaki her st.* çağrısı salt okunur kopyadan geçer

PAZARLAR = pazarlar()
AD = {p.kod: p.ad for p in PAZARLAR}
HAZIR = [p for p in PAZARLAR if p.hazir()]


def tablo(sql, *args):
    with db.baglan() as c:
        return pd.read_sql_query(sql, c, params=args)


# ------------------------------------------------------------------ yan menü
rozet = ('<span class="rozet canli">● CANLI MOD</span>' if islemler.canli_mod()
         else '<span class="rozet test">● TEST MODU</span>')
@st.cache_resource
def _logo_veri():
    """Logoyu sayfaya gömer; bulutta /app/static adresi açılmasa da görünür."""
    import base64
    return "data:image/png;base64," + base64.b64encode((KLASOR / "static" / "logo.png").read_bytes()).decode()


st.markdown(f'<div class="ust"><img src="{_logo_veri()}" alt="MEDIKALONE">{rozet}</div>',
            unsafe_allow_html=True)
from pazar import muhasebe, zamanli  # noqa: E402
muhasebe.kur()
if ROL != "yonetici":
    db.salt_okunur(True)  # bu noktadan sonra bu oturumda veritabanına yazılamaz
    st.caption("👁 Görüntüleme hesabı: veriler görünür, değişiklik yapılamaz.")
PTL = lambda x: f"{x:,.2f} ₺".replace(",", "X").replace(".", ",").replace("X", ".")  # noqa: E731
# 6 ana başlık; birden fazla sayfası olanların altında küçük ikinci seçici çıkar.
GRUPLAR = {
    "🏠 Ana Sayfa": ["Ana Sayfa"],
    "📦 Siparişler": ["Siparişler"],
    "🗂️ Ürünler": ["Ürünler ve Stok", "Ürün Eşleştirme", "İlanlar", "N11 İlanları"],
    "📊 Muhasebe": ["Muhasebe"],
    "🔄 Gönderim": ["Senkronizasyon", "Fiyat Ayarları", "Zamanlı Görevler"],
    "⚙️ Ayarlar": ["Ayarlar", "Kayıtlar"],
}
if ROL != "yonetici":  # izleyiciye yalnızca görüntüleme sayfaları
    GRUPLAR = {
        "🏠 Ana Sayfa": ["Ana Sayfa"],
        "📦 Siparişler": ["Siparişler"],
        "🗂️ Ürünler": ["Ürünler ve Stok", "İlanlar"],
        "📊 Muhasebe": ["Muhasebe"],
    }
ALT_AD = {"Ürünler ve Stok": "Stok ve fiyat", "Ürün Eşleştirme": "Eşleştirme", "İlanlar": "İlanlar",
          "N11 İlanları": "N11 ilanları", "Senkronizasyon": "Pazaryerine gönder",
          "Fiyat Ayarları": "Fiyat farkı", "Zamanlı Görevler": "Zamanlı görevler",
          "Ayarlar": "Bağlantılar", "Kayıtlar": "Geçmiş kayıtlar"}
grup = st.pills("Menü", list(GRUPLAR), default="🏠 Ana Sayfa", key="menu", label_visibility="collapsed") \
    or "🏠 Ana Sayfa"
alt = GRUPLAR[grup]
if len(alt) > 1:
    sayfa = st.segmented_control("Bölüm", alt, default=alt[0], key=f"alt_{grup}", label_visibility="collapsed",
                                 format_func=lambda s: ALT_AD.get(s, s)) or alt[0]
else:
    sayfa = alt[0]


# ------------------------------------------------------- yeni sipariş bildirimi
@st.cache_resource
def _bip_wav():
    """Üç notalı kısa uyarı sesi (dosya yok, kodla üretilir)."""
    import io
    import math
    import struct
    import wave
    hz, ses = 22050, []
    for frekans, sure in ((880, 0.16), (1175, 0.16), (1568, 0.30)):
        n = int(hz * sure)
        ses += [int(9000 * min(1, i / 200, (n - i) / 400) * math.sin(2 * math.pi * frekans * i / hz))
                for i in range(n)]
        ses += [0] * int(hz * 0.03)
    tampon = io.BytesIO()
    with wave.open(tampon, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(hz)
        w.writeframes(struct.pack(f"<{len(ses)}h", *ses))
    return tampon.getvalue()


@st.cache_resource
def _son_okuma():
    return {"t": 0.0}  # tüm oturumlar için ortak: pazaryerini en sık 50 sn'de bir yokla


def _bildir(metin):
    st.toast(metin, icon="🔔")
    st.audio(_bip_wav(), format="audio/wav", autoplay=True)
    st.markdown("<style>[data-testid='stAudio']{display:none}</style>", unsafe_allow_html=True)


@st.fragment(run_every="60s")
def _siparis_nobeti():
    """Sayfa açıkken 60 sn'de bir yeni sipariş var mı bakar; varsa uyarı ve ses verir."""
    import time
    if ROL != "yonetici":
        db.salt_okunur(True)  # izleyici yalnızca veritabanını izler, pazaryerini okuyup yazmaz
    elif HAZIR and time.time() - _son_okuma()["t"] > 50:
        _son_okuma()["t"] = time.time()
        for p in HAZIR:
            try:
                zamanli._siparis_oku(p.kod, 2)  # salt okuma: stoğa dokunmaz
            except Exception:
                pass  # geçici bağlantı hatası bir sonraki turda tekrar denenir
    n = int(tablo("SELECT COUNT(*) n FROM siparisler")["n"][0])
    onceki = st.session_state.get("sip_say")
    st.session_state["sip_say"] = n
    if onceki is not None and n > onceki:
        yeni = tablo(f"SELECT pazar, tutar FROM siparisler ORDER BY rowid DESC LIMIT {n - onceki}")
        ozet = ", ".join(f"{AD.get(r.pazar, r.pazar)} {PTL(r.tutar)}" for r in yeni.itertuples())
        _bildir(f"🛒 {n - onceki} yeni sipariş: {ozet}")


_siparis_nobeti()


# ----------------------------------------------------------------- sayfalar
if sayfa == "Ana Sayfa":
    from datetime import date, timedelta
    bit = date.today().isoformat()
    bas = (date.today() - timedelta(days=30)).isoformat()
    o = muhasebe.ozet(bas, bit)
    a, b, c, d = st.columns(4)
    a.metric("💵 Gelir (30 gün)", PTL(o["gelir"]))
    b.metric("📈 Net kâr", PTL(o["net"]))
    c.metric("📦 Sipariş", int(tablo("SELECT COUNT(*) n FROM siparisler")["n"][0]))
    d.metric("🛍️ İlan", int(tablo("SELECT COUNT(*) n FROM eslesme")["n"][0]))
    if st.button("🔄 Hepsini güncelle (sadece okur)", type="primary", use_container_width=True,
                 disabled=not HAZIR):
        with st.spinner("İlanlar ve siparişler okunuyor..."):
            for g in ("urunler", "siparisler"):
                st.write(zamanli.calistir(g))
        st.rerun()
    if o["maliyeti yok"]:
        st.warning(f"{o['maliyeti yok']} satırın alış fiyatı yok. Muhasebe sayfasından gir, kâr doğru çıksın.")
    gunluk = satir = muhasebe.satirlar_tablosu(bas, bit)
    if not gunluk.empty:
        st.markdown("#### Günlük gelir")
        st.bar_chart(gunluk.groupby("tarih")["gelir"].sum(), height=180)
    st.markdown("#### Pazaryerleri")
    kolonlar = st.columns(len(PAZARLAR))
    for k, p in zip(kolonlar, PAZARLAR):
        with k:
            durum = "✅ Bağlı" if p.hazir() else "❌ Eksik bilgi: " + ", ".join(p.eksikler())
            st.markdown(f'<div class="kart pz {p.kod}"><h4>{p.ad}</h4><p>{durum}</p></div>', unsafe_allow_html=True)
            if p.hazir():
                if st.button("Bağlantıyı test et", key=f"test_{p.kod}", use_container_width=True):
                    with st.spinner("Deneniyor..."):
                        try:
                            n = len(p.urunleri_getir())
                            st.success(f"Bağlantı çalışıyor. {n} ürün bulundu.")
                        except PazarHatasi as e:
                            st.error(str(e))

elif sayfa == "Siparişler":
    st.title("Siparişler")
    st.caption("🔔 Bu sayfa açıkken yeni sipariş gelirse 60 saniye içinde uyarı ve ses gelir.")
    if st.button("🔔 Bildirimi dene"):
        _bildir("🛒 Deneme: yeni sipariş bildirimi böyle görünür.")
    gun = st.slider("Son kaç gün?", 1, 14, 7)
    if st.button("Siparişleri oku (stoğa dokunmaz)", type="primary", disabled=not HAZIR):
        for p in HAZIR:
            with st.spinner(f"{p.ad} siparişleri okunuyor..."):
                try:
                    toplam, yeni = zamanli._siparis_oku(p.kod, gun)
                    st.success(f"{p.ad}: {toplam} sipariş, {yeni} yeni.")
                except PazarHatasi as e:
                    st.error(f"{p.ad}: {e}")
    secim = st.multiselect("Pazaryeri", list(AD), default=list(AD), format_func=AD.get)
    df = tablo("SELECT pazar, siparis_no, tarih, musteri, durum, tutar, satirlar "
               "FROM siparisler ORDER BY tarih DESC")
    df = df[df["pazar"].isin(secim)]
    if df.empty:
        st.info("Henüz sipariş yok. Yukarıdan çekebilirsin.")
    else:
        st.caption(f"{len(df)} sipariş · toplam {PTL(float(df['tutar'].sum()))}")
        for r in df.head(60).itertuples():
            urun = ", ".join(f"{l['adet']}x {(l['ad'] or l['sku'])[:50]}" for l in json.loads(r.satirlar))
            st.markdown(f'<div class="sip"><span class="etiket">{AD.get(r.pazar, r.pazar)}</span>'
                        f'<span class="etiket">{r.durum}</span><br><b>{PTL(r.tutar)}</b> '
                        f'<small>· {r.tarih} · {r.siparis_no}</small><br><small>{urun}</small></div>',
                        unsafe_allow_html=True)
        with st.expander("Tablo görünümü / indir"):
            df["pazar"] = df["pazar"].map(AD)
            df["ürünler"] = df.pop("satirlar").map(
                lambda s: ", ".join(f"{l['adet']}x {l['ad'] or l['sku']}" for l in json.loads(s)))
            st.dataframe(df, hide_index=True)
            st.download_button("CSV indir", df.to_csv(index=False).encode("utf-8-sig"), "siparisler.csv")

elif sayfa == "İlanlar":
    st.title("İlanlar")
    st.caption("Üç pazaryerindeki ilanlar tek listede. Sadece okuma.")
    if st.button("İlanları pazaryerlerinden oku", type="primary", disabled=not HAZIR):
        for p in HAZIR:
            with st.spinner(f"{p.ad} okunuyor..."):
                try:
                    n, yeni = islemler.urunleri_cek(p.kod)
                    st.success(f"{p.ad}: {n} ilan.")
                except PazarHatasi as e:
                    st.error(f"{p.ad}: {e}")
    e = tablo("SELECT pazar, pazar_sku, ad, pazar_stok, pazar_fiyat FROM eslesme ORDER BY ad")
    if e.empty:
        st.info("İlan yok. Yukarıdan oku.")
    else:
        f1, f2 = st.columns([1, 2])
        sec = f1.multiselect("Pazaryeri", list(AD), default=list(AD), format_func=AD.get)
        ara = f2.text_input("Ara (ad veya kod)")
        e = e[e["pazar"].isin(sec)]
        if ara:
            e = e[e["ad"].str.contains(ara, case=False, na=False) | e["pazar_sku"].str.contains(ara, case=False, na=False)]
        sayim = e.groupby("pazar").size()
        cols = st.columns(max(len(sayim), 1))
        for k, (pz, n) in zip(cols, sayim.items()):
            k.metric(AD.get(pz, pz), int(n))
        e["pazar"] = e["pazar"].map(AD)
        st.dataframe(e.rename(columns={"pazar_sku": "stok kodu", "ad": "ürün", "pazar_stok": "stok",
                                       "pazar_fiyat": "fiyat"}), hide_index=True,
                     column_config={"fiyat": st.column_config.NumberColumn("fiyat", format="%.2f ₺")})

elif sayfa == "Muhasebe":
    from datetime import date, timedelta
    st.title("Muhasebe")
    d1, d2 = st.columns(2)
    bas = d1.date_input("Başlangıç", date.today() - timedelta(days=30)).isoformat()
    bit = d2.date_input("Bitiş", date.today()).isoformat()
    o = muhasebe.ozet(bas, bit)
    a, b, c = st.columns(3)
    a.metric("Gelir", PTL(o["gelir"]))
    b.metric("Alış maliyeti", PTL(o["alış"]))
    c.metric("Net (giderler dahil)", PTL(o["net"]))
    a, b, c = st.columns(3)
    a.metric("Komisyon", PTL(o["komisyon"]))
    b.metric("Kargo", PTL(o["kargo"]))
    c.metric("Diğer gider", PTL(o["gider"]))
    if o["maliyeti yok"]:
        st.warning(f"{o['maliyeti yok']} satırın alış fiyatı yok. Kâr bu satırlar için hesaplanmadı.")
    t1, t2, t3, t4, t5 = st.tabs(["Ürün kârı", "Pazaryeri", "Alış fiyatları", "Giderler", "Oranlar"])
    with t1:
        k = muhasebe.urun_karlari(bas, bit)
        if k.empty:
            st.info("Bu aralıkta sipariş yok.")
        else:
            st.dataframe(k, hide_index=True)
            st.download_button("CSV indir", k.to_csv(index=False).encode("utf-8-sig"), "urun_kar.csv")
    with t2:
        s = muhasebe.satirlar_tablosu(bas, bit)
        if not s.empty:
            g = s.groupby("pazar", as_index=False)[["gelir", "komisyon", "kargo", "net kâr"]].sum()
            g["pazar"] = g["pazar"].map(AD)
            st.bar_chart(g.set_index("pazar")[["gelir", "net kâr"]])
            st.dataframe(g, hide_index=True)
    with t3:
        st.caption("Ana ürün başına alış fiyatı (KDV hariç). Doldurup kaydet.")
        u = tablo("SELECT u.sku, u.ad, COALESCE(m.alis,0) alis, COALESCE(m.kdv,20) kdv FROM urunler u "
                  "LEFT JOIN maliyet m ON m.sku=u.sku ORDER BY u.ad")
        if u.empty:
            st.info("Önce ilanları oku.")
        else:
            du = st.data_editor(u, hide_index=True, disabled=["sku", "ad"], key="maliyet_ed")
            if st.button("Alış fiyatlarını kaydet", type="primary"):
                for r in du.itertuples():
                    if r.alis:
                        muhasebe.maliyet_yaz(r.sku, r.alis, r.kdv)
                st.success("Kaydedildi.")
    with t4:
        with st.form("gider_form", clear_on_submit=True):
            x1, x2, x3 = st.columns(3)
            kalem = x1.text_input("Kalem (reklam, ambalaj, kira...)")
            tutar = x2.number_input("Tutar (₺)", min_value=0.0, step=10.0)
            tarih = x3.date_input("Tarih", date.today())
            if st.form_submit_button("Gider ekle") and kalem and tutar:
                muhasebe.gider_ekle(tarih.isoformat(), kalem, tutar)
                st.rerun()
        gd = muhasebe.giderler(bas, bit)
        if not gd.empty:
            st.dataframe(gd, hide_index=True)
            sil = st.selectbox("Silinecek gider no", [None] + list(gd["id"]))
            if sil and st.button("Seçili gideri sil"):
                muhasebe.gider_sil(sil)
                st.rerun()
    with t5:
        st.caption("Komisyon (%) ve sipariş başı kargo (₺). Gerçek oranları pazaryeri panelinden bak.")
        for p in PAZARLAR:
            c1, c2 = st.columns(2)
            km = c1.number_input(f"{p.ad} komisyon %", value=muhasebe.komisyon(p.kod), step=0.5, key=f"km_{p.kod}")
            kg = c2.number_input(f"{p.ad} kargo ₺/sipariş", value=muhasebe.kargo(p.kod), step=1.0, key=f"kg_{p.kod}")
            if km != muhasebe.komisyon(p.kod):
                db.ayar_yaz(f"komisyon_{p.kod}", km)
            if kg != muhasebe.kargo(p.kod):
                db.ayar_yaz(f"kargo_{p.kod}", kg)

elif sayfa == "Zamanlı Görevler":
    st.title("Zamanlı Görevler")
    st.caption("Sadece okur: ilan, sipariş, rapor. Pazaryerine bir şey göndermez, stoğu düşmez.")
    st.info("Arka planda çalışması için `zamanli_calistir.py` açık olmalı (zamanli_baslat.bat).")
    for k, g in zamanli.gorevler().items():
        with st.container(border=True):
            st.markdown(f"**{g['ad']}**")
            a, b = st.columns(2)
            acik = a.toggle("Açık", value=g["acik"], key=f"z_acik_{k}")
            aralik = b.number_input("Aralık (dakika)", 5, 10080, int(g["aralik"]), key=f"z_ar_{k}")
            if acik != g["acik"] or aralik != g["aralik"]:
                zamanli.gorev_ayarla(k, acik=acik, aralik=int(aralik))
            st.caption(f"Son çalışma: {g.get('son', '—')} · {g.get('son_sonuc', '')}")
            if st.button("Şimdi çalıştır", key=f"z_run_{k}"):
                with st.spinner("Çalışıyor..."):
                    st.write(zamanli.calistir(k))

elif sayfa == "Ürünler ve Stok":
    st.title("Ürünler ve Stok")
    st.caption("Buradaki stok ve fiyat esas alınır. Pazaryerlerine bu değerler gönderilir.")
    if st.button("Ürünleri pazaryerlerinden çek", type="primary", disabled=not HAZIR):
        for p in HAZIR:
            with st.spinner(f"{p.ad} ürünleri çekiliyor..."):
                try:
                    n, yeni = islemler.urunleri_cek(p.kod)
                    st.success(f"{p.ad}: {n} ürün, {yeni} yeni.")
                except PazarHatasi as e:
                    st.error(f"{p.ad}: {e}")
    df = tablo("SELECT sku, ad, stok, fiyat FROM urunler ORDER BY ad")
    ara = st.text_input("Ara (ad veya stok kodu)")
    if ara:
        df = df[df["ad"].str.contains(ara, case=False, na=False) |
                df["sku"].str.contains(ara, case=False, na=False)]
    if df.empty:
        st.info("Ürün yok. Önce pazaryerlerinden çek.")
    else:
        duzen = st.data_editor(
            df, hide_index=True, disabled=["sku", "ad"], key="urun_editor",
            column_config={
                "sku": "Stok kodu", "ad": "Ürün adı",
                "stok": st.column_config.NumberColumn("Stok", min_value=0, step=1),
                "fiyat": st.column_config.NumberColumn("Fiyat (TL)", min_value=0.0, format="%.2f"),
            })
        if st.button("Değişiklikleri kaydet"):
            with db.baglan() as c:
                for _, r in duzen.iterrows():
                    c.execute("UPDATE urunler SET stok=?, fiyat=?, guncelleme=? WHERE sku=?",
                              (int(r["stok"]), float(r["fiyat"]), db.simdi(), r["sku"]))
            db.kayit_ekle("-", "ürün düzenleme", f"{len(duzen)} satır kaydedildi")
            st.success("Kaydedildi. Pazaryerlerine göndermek için Senkronizasyon sayfasına git.")
        with st.expander("Pazaryerlerindeki durum"):
            e = tablo("SELECT pazar, sku, ad, pazar_stok, pazar_fiyat FROM eslesme ORDER BY sku, pazar")
            e["pazar"] = e["pazar"].map(AD)
            st.dataframe(e, hide_index=True)

elif sayfa == "Ürün Eşleştirme":
    st.title("Ürün Eşleştirme")
    st.write("Aynı ürünün stok kodu pazaryerlerinde farklıysa burada birbirine bağla.")
    st.caption("Bağlanan ürünler tek stok paylaşır. Birinde satış olunca hepsinde düşer.")
    kod = st.selectbox("Pazaryeri", list(AD), index=min(1, len(AD) - 1), format_func=AD.get)
    e = tablo("SELECT e.pazar_sku, e.sku, e.ad, e.pazar_stok, e.pazar_fiyat FROM eslesme e "
              "WHERE e.pazar=? ORDER BY e.pazar_sku", kod)
    if e.empty:
        st.info("Bu pazaryerinden ürün yok. Önce 'Ürünler ve Stok' sayfasından ürünleri çek.")
    else:
        u = tablo("SELECT sku, ad FROM urunler ORDER BY ad")
        secenek = {r.sku: f"{r.ad[:60]} [{r.sku}]" for r in u.itertuples()}
        for r in e.itertuples():  # kendi kodunu da seçenek olarak sun
            secenek.setdefault(r.pazar_sku, f"(kendi ürünü) [{r.pazar_sku}]")
        geri = {v: k for k, v in secenek.items()}
        e["bagli"] = e["sku"].map(lambda s: secenek.get(s, s))
        duzen = st.data_editor(
            e[["pazar_sku", "ad", "pazar_stok", "pazar_fiyat", "bagli"]], hide_index=True,
            disabled=["pazar_sku", "ad", "pazar_stok", "pazar_fiyat"], key=f"esle_{kod}",
            column_config={
                "pazar_sku": f"{AD[kod]} stok kodu", "ad": "Ad",
                "pazar_stok": "Stok", "pazar_fiyat": "Fiyat",
                "bagli": st.column_config.SelectboxColumn("Bağlı olduğu ana ürün",
                                                          options=list(secenek.values()), required=True),
            })
        if st.button("Eşleştirmeleri kaydet", type="primary"):
            n = 0
            for r in duzen.itertuples():
                try:
                    n += islemler.eslestir(kod, r.pazar_sku, geri[r.bagli])
                except ValueError as hata:
                    st.error(str(hata))
            st.success(f"{n} eşleştirme kaydedildi.")
            st.rerun()

elif sayfa == "Fiyat Ayarları":
    st.title("Fiyat Ayarları")
    acik = st.toggle("Fiyatları da pazaryerlerine gönder", value=islemler.fiyat_gonderimi_acik())
    if acik != islemler.fiyat_gonderimi_acik():
        db.ayar_yaz("fiyat_gonder", acik)
        st.toast("Kaydedildi.")
    if not acik:
        st.info("Kapalı: sadece stok gönderilir. Pazaryerlerindeki fiyatlara dokunulmaz.")
    else:
        st.warning("Açık: pazaryerlerindeki fiyatlar, ana fiyat + aşağıdaki yüzde ile değiştirilir.")
    st.divider()
    st.write("Her pazaryeri için ana fiyata yüzde kaç eklensin?")
    st.caption("Örnek: ana fiyat 100 TL, Trendyol için %10 → Trendyol'da 110 TL olur.")
    for p in PAZARLAR:
        deger = st.number_input(f"{p.ad} (%)", value=islemler.fiyat_farki(p.kod),
                                step=1.0, key=f"fark_{p.kod}")
        if deger != islemler.fiyat_farki(p.kod):
            db.ayar_yaz(f"fiyat_fark_{p.kod}", deger)
            st.toast(f"{p.ad} fiyat farkı kaydedildi.")

elif sayfa == "Senkronizasyon":
    st.title("Senkronizasyon")
    stok_acik = st.toggle("Stokları pazaryerlerine gönder", value=islemler.stok_gonderimi_acik())
    if stok_acik != islemler.stok_gonderimi_acik():
        db.ayar_yaz("stok_gonder", stok_acik)
        st.rerun()
    if not stok_acik and not islemler.fiyat_gonderimi_acik():
        st.info("Stok ve fiyat gönderimi kapalı. Pazaryerlerine hiçbir şey gönderilmez.")
    st.write("Ana stok/fiyat ile pazaryerlerindeki farklar:")
    farklar = islemler.farklari_bul()
    if not farklar:
        st.success("Fark yok. Her şey güncel.")
    else:
        df = pd.DataFrame(farklar)
        df["pazar"] = df["pazar"].map(AD)
        st.dataframe(df[["pazar", "sku", "ad", "mevcut_stok", "stok", "mevcut_fiyat", "fiyat"]].rename(
            columns={"mevcut_stok": "şu anki stok", "stok": "yeni stok",
                     "mevcut_fiyat": "şu anki fiyat", "fiyat": "yeni fiyat"}), hide_index=True)
        etiket = "Pazaryerlerine gönder" if islemler.canli_mod() else "Gönder (TEST: gönderilmez)"
        onay = True
        if islemler.canli_mod():
            onay = st.checkbox(f"{len(farklar)} değişikliği gerçekten göndermek istiyorum.")
        if st.button(etiket, type="primary", disabled=not onay):
            with st.spinner("Gönderiliyor..."):
                for kod, mesaj in islemler.farklari_gonder(farklar).items():
                    (st.error if mesaj.startswith("HATA") else st.info)(f"{AD.get(kod, kod)}: {mesaj}")

elif sayfa == "N11 İlanları":
    from pazar import n11_ilan
    from pazar.pazaryerleri import _env
    st.title("N11 İlanları")
    st.write("Trendyol'daki ilanlar N11 için hazırlanır: aynı başlık, açıklama ve fotoğraflar.")
    st.caption(f"Fiyat: Trendyol fiyatı + %{n11_ilan.FIYAT_FARKI}. Stok: 0. Elektronikler hariç.")

    if st.button("Trendyol'dan taslakları hazırla / yenile", disabled=not PAZARLAR[0].hazir()):
        with st.spinner("Hazırlanıyor... (hiçbir şey gönderilmez)"):
            try:
                n, atla = n11_ilan.taslaklari_hazirla()
                st.success(f"{n} taslak hazır. {atla} elektronik ürün atlandı.")
            except PazarHatasi as e:
                st.error(str(e))

    tum = n11_ilan.taslaklar()
    if not tum:
        st.info("Henüz taslak yok. Yukarıdaki düğmeye bas.")
    else:
        a, b, c = st.columns(3)
        a.metric("Hazır", sum(t["durum"] == "hazir" for t in tum))
        b.metric("Eksik bilgi var", sum(t["durum"] == "eksik" for t in tum))
        c.metric("Gönderildi", sum(t["durum"] == "gonderildi" for t in tum))

        etiket = {"hazir": "✅ Hazır", "eksik": "⚠️ Eksik", "gonderildi": "📤 Gönderildi"}
        for t in tum:
            renk = next((o["gorunen"] for o in t["ozellikler"] if o["ad"] == "Renk"), "")
            renk_ek = f" ({renk})" if renk and renk.lower() not in t["baslik"].lower() else ""
            baslik = f"{etiket.get(t['durum'], t['durum'])} · {t['baslik'][:70]}{renk_ek} · {t['fiyat']:.2f} TL"
            with st.expander(baslik):
                sol, sag = st.columns([1, 2])
                with sol:
                    if t["gorseller"]:
                        st.image(t["gorseller"][0])
                        if len(t["gorseller"]) > 1:
                            st.caption(f"+{len(t['gorseller']) - 1} fotoğraf daha")
                with sag:
                    st.write(f"**Kategori:** {t['kategori_ad'] or '—'}")
                    st.write(f"**Marka:** {t['marka']}")
                    st.write(f"**Fiyat:** {t['trendyol_fiyat']} TL → **{t['fiyat']:.2f} TL** · "
                             f"**Stok:** 0 · **KDV:** %{t['kdv']} · "
                             f"**Kargoya verme:** {t.get('hazirlik', 1)} gün")
                    st.write(f"**Barkod:** {t['barkod']} · **Stok kodu:** {t['stokKodu']}")
                    st.write("**Özellikler:** " + ", ".join(f"{o['ad']}: {o['gorunen']}" for o in t["ozellikler"]))
                    for u in t["uyarilar"]:
                        st.warning(u)
                    if t["mesaj"]:
                        st.info(t["mesaj"])
                for e in t["eksik"]:
                    secenekler = {s["value"]: s["id"] for s in e["secenekler"]}
                    secim = st.selectbox(f"Zorunlu: {e['ad']}", ["— seç —"] + list(secenekler),
                                         key=f"eksik_{t['barkod']}_{e['id']}")
                    if secim != "— seç —" and st.button("Kaydet", key=f"kaydet_{t['barkod']}_{e['id']}"):
                        n11_ilan.eksik_doldur(t["barkod"], e["id"], secenekler[secim])
                        st.rerun()
                with st.popover("Açıklamayı gör"):
                    st.html(t["aciklama"] or "<i>Açıklama yok</i>")

        st.divider()
        st.subheader("N11'e gönder")
        sablon = _env("N11_TESLIMAT_SABLONU")
        if not sablon:
            st.warning("Önce N11 satıcı panelinde bir teslimat şablonu oluştur, adını .env dosyasına "
                       "`N11_TESLIMAT_SABLONU=` satırına yaz.")
        hazirlar = [t for t in tum if t["durum"] == "hazir"]
        secili = st.multiselect("Gönderilecek ilanlar", [t["barkod"] for t in hazirlar],
                                default=[t["barkod"] for t in hazirlar],
                                format_func=lambda b: next(f"{t['baslik'][:60]} [{b}]" for t in hazirlar
                                                           if t["barkod"] == b))
        canli = islemler.canli_mod()
        onay = st.checkbox(f"{len(secili)} ilanı N11'de yayınlamak istiyorum.") if canli else True
        etiket_btn = "N11'e gönder" if canli else "Gönder (TEST: gönderilmez, sadece paket gösterilir)"
        if st.button(etiket_btn, type="primary", disabled=not (secili and sablon and onay)):
            try:
                mesaj, paket = n11_ilan.gonder(secili, canli)
                st.success(mesaj)
                with st.expander("Gönderilen bilgi"):
                    st.json(paket)
            except PazarHatasi as e:
                st.error(str(e))

elif sayfa == "Kayıtlar":
    st.title("Kayıtlar")
    st.dataframe(tablo("SELECT * FROM kayit ORDER BY zaman DESC LIMIT 500"), hide_index=True)

elif sayfa == "Ayarlar":
    st.title("Ayarlar")
    st.write("API bilgileri **.env** dosyasında durur. Bu dosyayı sadece sen düzenlersin.")
    st.write("Dosyayı açmak için klasördeki **ayarlari_ac.bat** dosyasına çift tıkla.")
    st.write("Kaydettikten sonra bu sayfayı yenile (F5).")
    for p in PAZARLAR:
        st.subheader(p.ad)
        for alan in p.gerekli:
            st.write(("✅ " if alan not in p.eksikler() else "❌ ") + alan)
    st.subheader("Mod")
    st.write("Canlı moda geçmek için .env dosyasında `CANLI_MOD=evet` yaz.")
