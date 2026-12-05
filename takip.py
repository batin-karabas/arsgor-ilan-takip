"""Resmî Gazete'deki üniversite ilanlarını tarar; seçilen bölümlerde
Araştırma Görevlisi kadrosu olan yeni ilanları Telegram ve/veya e-posta ile bildirir.
İsteğe bağlı olarak kamu kurumlarının (bakanlık, belediye vb.) personel alım
ilanlarından seçilen bölümlere uyanları da bildirir.

Kullanım:
    python takip.py                  # normal çalışma
    python takip.py --deneme         # bildirim göndermez, kaydetmez; sonuçları yazdırır
    python takip.py --test-bildirimi # tek bir test mesajı gönderir
    python takip.py --haftalik-ozet  # normal çalışır ve haftalık özeti hemen gönderir
"""

from __future__ import annotations

import argparse
import datetime as dt
import html
import io
import json
import os
import re
import shutil
import smtplib
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from email.mime.text import MIMEText
from pathlib import Path

import pypdf
import requests
import yaml

KOK = Path(__file__).resolve().parent
AYAR_DOSYASI = KOK / "ayarlar.yaml"
DURUM_DOSYASI = KOK / "gorulen_ilanlar.json"

RG = "https://www.resmigazete.gov.tr/ilanlar/eskiilanlar"
HEADERS = {"User-Agent": "arsgor-ilan-takip/1.0 (kisisel ilan bildirim betigi)"}
ILK_CALISMA_SINIRI = 20


# ----------------------------------------------------------------- metin

_TR = str.maketrans({"ç": "c", "ğ": "g", "ı": "i", "ö": "o", "ş": "s", "ü": "u",
                     "â": "a", "î": "i", "û": "u"})


def normalize(metin: str) -> str:
    """Türkçe büyük/küçük harf ve aksan farklarını yok sayar."""
    metin = metin.replace("İ", "i").replace("I", "ı").lower().translate(_TR)
    return re.sub(r"\s+", " ", metin).strip()


def html_metin(icerik: str) -> str:
    icerik = re.sub(r"(?is)<(style|script|xml)[^>]*>.*?</\1>", " ", icerik)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", icerik))).strip()


# ----------------------------------------------------------------- eşleştirme

@dataclass
class Sonuc:
    eslesti: bool
    okunamadi: bool = False
    iptal: bool = False
    duzeltme: bool = False
    satirlar: list[str] = field(default_factory=list)


# İlan kodu: "26-086", "2026-24", "2026/ 54" (ama "30.11.2026" gibi tarihler değil)
KADRO_KODU = re.compile(r"^\s*\d{2,4}\s*[-/.]\s*\d{1,4}(?![./]\d)\b")
# Sıra numarasıyla başlayan satır: "1 Bucak ...", "2. Başvurular ...", "3)" ya da tek başına "4"
SIRA_NO = re.compile(r"^\s*\d{1,3}\s*(?:[.)-]\s*)?(?:$|[A-ZÇĞİÖŞÜ(])")
YAKINLIK = 250  # blok yoksa: unvan ile bölüm en fazla bu kadar karakter uzak olabilir


def _parcala(satirlar: list[str], baslangiclar: list[int]) -> list[str]:
    bloklar = []
    for k, bas in enumerate(baslangiclar):
        son = baslangiclar[k + 1] if k + 1 < len(baslangiclar) else min(len(satirlar), bas + 8)
        bloklar.append(" ".join(satirlar[bas:son]))
    return bloklar


def kadro_bloklari(metin: str) -> tuple[list[str], bool]:
    """Metni kadro kayıtlarına böler; (bloklar, kesin_mi) döndürür.

    1) '26-086 Fakülte Bölüm ... Arş. Gör.' gibi ilan koduyla başlayan kayıtlar,
    2) '1 Fakülte ...', '2. ...' ya da tek başına '3' gibi numarayla başlayan satırlar
       (genel şart maddeleri ve sayfa numaraları da sınır sayılır; zararı yoktur),
    3) hiçbiri yoksa unvanın çevresindeki satırlar (kesin değil).
    """
    satirlar = [s.strip() for s in metin.splitlines() if s.strip()]
    kodlu = [i for i, s in enumerate(satirlar) if KADRO_KODU.match(s)]
    if len(kodlu) >= 3:
        return _parcala(satirlar, kodlu), True
    sirali = [i for i, s in enumerate(satirlar) if SIRA_NO.match(s)]
    if len(sirali) >= 3:
        return _parcala(satirlar, sirali), True
    return [" ".join(satirlar[max(0, i - 3):i + 5]) for i in range(len(satirlar))], False


def _bas(ifade: str, n: str) -> int:
    """İfadenin sözcük başında geçtiği ilk konum ('fizik' ≠ 'fiziki'nin içi değil, başı sayılır; 'biyofizik' sayılmaz)."""
    m = re.search(r"(?<!\w)" + re.escape(ifade), n)
    return m.start() if m else -1


def _yakin_mi(n: str, unvanlar: list[str], bolum: str) -> bool:
    u_konum = [m.start() for u in unvanlar for m in re.finditer(re.escape(u), n)]
    b_konum = [m.start() for m in re.finditer(r"(?<!\w)" + re.escape(bolum), n)]
    return any(abs(x - y) <= YAKINLIK for x in u_konum for y in b_konum)


def eslestir(metin: str, ayar: dict) -> Sonuc:
    unvanlar = [normalize(u) for u in ayar["unvan_ifadeleri"]]
    bolumler = [normalize(b) for b in ayar["bolumler"]]
    if len(normalize(metin)) < 300:  # taranmış (resim) PDF
        return Sonuc(eslesti=False, okunamadi=True)

    bulunan = []
    bloklar, kesin = kadro_bloklari(metin)
    for blok in bloklar:
        duz = re.sub(r"\s+", " ", blok).strip()
        n = normalize(duz)  # harf sayısı korunur, konumlar 'duz' ile aynıdır
        if not any(u in n for u in unvanlar):
            continue
        uyan = [b for b in bolumler if _bas(b, n) >= 0 and (kesin or _yakin_mi(n, unvanlar, b))]
        konum = min((_bas(b, n) for b in uyan), default=-1)
        if konum < 0:
            continue
        bas = max(0, konum - 100)
        ozet = ("…" if bas else "") + duz[bas:bas + 280] + ("…" if bas + 280 < len(duz) else "")
        if ozet not in bulunan:
            bulunan.append(ozet)
    bas = normalize(metin)[:600]
    return Sonuc(bool(bulunan), satirlar=bulunan, iptal="iptal ilan" in bas,
                 duzeltme="duzeltme ilan" in bas)


# Kamu ilanının başında geçerse personel alım ilanı sayılır
ALIM_IFADESI = re.compile(r"alim ilan|alimi ilan|giris sinavi|yarisma sinav|sinav ilan|personel alim"
                          r"|isci alim|memur alim|istihdam edilmek|calistirilmak uzere|atanmak uzere"
                          r"|alinacaktir")


def eslestir_kamu(metin: str, ayar: dict) -> Sonuc:
    """Kamu kurumu ilanı: personel alım ilanıysa ve metinde takip edilen bir bölüm/meslek
    geçiyorsa eşleşir (unvan aranmaz; 'Ziraat Mühendisi' kadrosu ya da 'ziraat
    fakültesinden mezun olmak' şartı gibi)."""
    bolumler = [normalize(b) for b in (ayar.get("kamu_bolumler") or ayar["bolumler"])]
    tam = normalize(metin)
    if len(tam) < 300:
        return Sonuc(eslesti=False, okunamadi=True)
    if not ALIM_IFADESI.search(tam[:800]):
        return Sonuc(eslesti=False)
    satirlar = [re.sub(r"\s+", " ", s).strip() for s in metin.splitlines() if s.strip()]
    bulunan, son_kullanilan = [], -1
    for i, satir in enumerate(satirlar):
        if i <= son_kullanilan:
            continue  # bir önceki alıntının içinde kaldı
        if not any(_bas(b, normalize(satir)) >= 0 for b in bolumler):
            continue
        duz = " ".join(satirlar[max(0, i - 1):i + 3])
        n = normalize(duz)
        konum = min(k for k in (_bas(b, n) for b in bolumler) if k >= 0)
        bas = max(0, konum - 100)
        bulunan.append(("…" if bas else "") + duz[bas:bas + 280] + ("…" if bas + 280 < len(duz) else ""))
        son_kullanilan = i + 2
    bas = tam[:600]
    return Sonuc(bool(bulunan), satirlar=bulunan, iptal="iptal ilan" in bas,
                 duzeltme="duzeltme ilan" in bas)


# ----------------------------------------------------------------- son başvuru tarihi

_AYLAR = {"ocak": 1, "subat": 2, "mart": 3, "nisan": 4, "mayis": 5, "haziran": 6, "temmuz": 7,
          "agustos": 8, "eylul": 9, "ekim": 10, "kasim": 11, "aralik": 12}
_TARIH = r"(\d{1,2})\s*[./-]\s*(\d{1,2})\s*[./-]\s*(\d{4})"
_TARIH_YAZI = r"(\d{1,2})\s+(" + "|".join(_AYLAR) + r")\s+(\d{4})"
_SAYI_YAZI = {"on bes": 15, "yirmi": 20, "on": 10, "otuz": 30, "yedi": 7}


def _tarih(g, a, y) -> dt.date | None:
    try:
        ay = int(a) if str(a).isdigit() else _AYLAR[a]
        return dt.date(int(y), ay, int(g))
    except (ValueError, KeyError):
        return None


def son_basvuru_tarihi(metin: str, yayim: dt.date, oncelikli: str = "") -> tuple[dt.date | None, bool]:
    """(tarih, hesaplandı_mı) döndürür.

    Önce açık yazılmış tarihlere bakar ('Son Başvuru Tarihi: 16.12.2026',
    '(02.12.2026-16.12.2026)'); yoksa 'yayım tarihinden itibaren 15 gün'
    ifadesinden hesaplar. 'oncelikli' (eşleşen kadro satırı) içinde tarih varsa o kullanılır.
    """
    def acik_tarihler(n: str) -> list[dt.date]:
        bulunan = []
        anahtar = r"(son basvuru tarih\w*|basvuru bitis tarih\w*|bitis tarih\w*|son basvuru)"
        for m in re.finditer(anahtar + r".{0,40}?(" + _TARIH + "|" + _TARIH_YAZI + ")", n):
            g = m.groups()
            t = _tarih(*g[2:5]) if g[2] else _tarih(*g[5:8])
            if t:
                bulunan.append(t)
        for m in re.finditer(_TARIH + r"\s*[-–—]\s*" + _TARIH, n):  # tarih aralığı
            bas, son = _tarih(*m.groups()[:3]), _tarih(*m.groups()[3:])
            if bas and son and 0 < (son - bas).days <= 60:
                bulunan.append(son)
        mantikli = [t for t in bulunan if 3 <= (t - yayim).days <= 90]
        return mantikli

    for kaynak in (oncelikli, metin):
        tarihler = acik_tarihler(normalize(kaynak)) if kaynak else []
        if tarihler:
            return min(tarihler), False

    n = normalize(metin)
    m = re.search(r"(yayim|yayin|ilan)\w*\s+tarih\w*\s+itibaren\s+(?:\([^)]{0,50}\)\s*)?"
                  r"\(?(?P<sayi>\d{1,2}|on bes|yirmi|otuz|on|yedi)\)?"
                  r"(?:\s*\(\w+(?:\s\w+)?\))?\s*(?:inci|nci|uncu|\.)?\s*(?P<is>is\s*)?gun", n)
    if m and not m.group("is"):  # iş günü hesaplanmaz; takvim günü varsayılır
        sayi = m.group("sayi")
        gun = int(sayi) if sayi.isdigit() else _SAYI_YAZI[sayi]
        return yayim + dt.timedelta(days=gun - 1), True
    return None, False


# ----------------------------------------------------------------- Resmî Gazete

@dataclass
class Ilan:
    anahtar: str      # ör. 20261203-4-19.pdf
    kurum: str
    url: str
    tarih: str
    kaynak: str = "universite"  # ya da "kamu"


def _get(url: str) -> requests.Response | None:
    r = requests.get(url, headers=HEADERS, timeout=60)
    if r.status_code == 404:
        return None
    r.raise_for_status()
    return r


def cesitli_ilanlar_sayfasi(gun: dt.date) -> tuple[str, str] | None:
    """O günün 'Çeşitli İlânlar' sayfasının (adres, html) ikilisini döndürür."""
    d = gun.strftime("%Y%m%d")
    klasor = f"{RG}/{gun:%Y}/{gun:%m}"
    for no in (4, 3, 5, 2, 6, 1, 7, 8, 9):  # genelde 4 numaralı bölüm
        url = f"{klasor}/{d}-{no}.htm"
        r = _get(url)
        if r is None or not r.content:
            continue
        icerik = r.content.decode("windows-1254", "replace")
        if "cesitli ilan" in normalize(html_metin(icerik))[:400]:
            return url, icerik
        time.sleep(0.3)
    return None


def cesitli_ilanlar(gun: dt.date, kamu: bool = False) -> list[Ilan]:
    """O günün üniversite ilanları; kamu=True ise diğer kurumların ilanları da."""
    sayfa = cesitli_ilanlar_sayfasi(gun)
    if not sayfa:
        return []
    sayfa_url, icerik = sayfa
    klasor = sayfa_url.rsplit("/", 1)[0]
    ilanlar = []
    for href, ic in re.findall(r'(?is)<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', icerik):
        kurum = html_metin(ic)
        n = normalize(kurum)
        dosya = href.rsplit("/", 1)[-1]
        if "universite" in n or "teknoloji enstitusu" in n:
            kaynak = "universite"
        elif kamu and kurum and dosya.lower().endswith((".pdf", ".htm")):
            kaynak = "kamu"
        else:
            continue
        url = href if href.startswith("http") else f"{klasor}/{dosya}"
        ilanlar.append(Ilan(dosya, kurum.rstrip(":"), url, gun.strftime("%d.%m.%Y"), kaynak))
    return ilanlar


def universite_ilanlari(gun: dt.date) -> list[Ilan]:
    return cesitli_ilanlar(gun, kamu=False)


def ocr_metni(pdf: bytes, en_fazla_sayfa: int = 12) -> str:
    """Resim olarak yüklenmiş PDF'i Türkçe metin tanıma ile okur (tesseract gerekir)."""
    if not (shutil.which("pdftoppm") and shutil.which("tesseract")):
        return ""
    with tempfile.TemporaryDirectory() as klasor:
        pdf_yolu = Path(klasor) / "ilan.pdf"
        pdf_yolu.write_bytes(pdf)
        subprocess.run(["pdftoppm", "-r", "200", "-gray", "-png", "-l", str(en_fazla_sayfa),
                        str(pdf_yolu), str(Path(klasor) / "s")], check=False, timeout=300,
                       capture_output=True)
        parcalar = []
        for resim in sorted(Path(klasor).glob("s*.png")):
            sonuc = subprocess.run(["tesseract", str(resim), "-", "-l", "tur", "--psm", "4"],
                                   capture_output=True, text=True, timeout=300, check=False)
            parcalar.append(sonuc.stdout)
        return "\n".join(parcalar)


def ilan_metni(ilan: Ilan) -> str:
    r = _get(ilan.url)
    if r is None:
        return ""
    if ilan.url.lower().endswith(".pdf"):
        okuyucu = pypdf.PdfReader(io.BytesIO(r.content))
        metin = "\n".join((s.extract_text() or "") for s in okuyucu.pages)
        sayfa_basi = len(normalize(metin)) / max(1, len(okuyucu.pages))
        if sayfa_basi < 250:  # taranmış resim (ya da yalnızca başlıkları okunan sayfalar): OCR
            metin = ocr_metni(r.content) or metin
        return metin
    metin = r.content.decode("windows-1254", "replace")
    metin = re.sub(r"(?i)<br\s*/?>|</p>|</tr>", "\n", metin)
    return "\n".join(html_metin(s) for s in metin.splitlines())


# ----------------------------------------------------------------- bildirim

def duz_metin(mesaj_html: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", mesaj_html))


def _telegram_istek(token: str, veri: dict) -> requests.Response:
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    for deneme in range(3):
        r = requests.post(url, timeout=30, data=veri)
        if r.status_code != 429 and r.status_code < 500:
            return r
        # Çok sık gönderim (429) ya da Telegram'da geçici sorun: bekleyip tekrar dene
        try:
            bekle = int(r.json().get("parameters", {}).get("retry_after", 5))
        except ValueError:
            bekle = 5
        time.sleep(min(bekle, 60) * (deneme + 1))
    return r


def telegram_gonder(mesaj_html: str) -> bool | None:
    """Gönderildiyse True, gönderilemediyse False, Telegram ayarlanmamışsa None döndürür."""
    token = (os.environ.get("TELEGRAM_BOT_TOKEN") or "").strip()
    chat_id = (os.environ.get("TELEGRAM_CHAT_ID") or "").strip()
    if not (token and chat_id):
        return None
    ortak = {"chat_id": chat_id, "disable_web_page_preview": "true"}
    try:
        if len(mesaj_html) <= 4000:
            r = _telegram_istek(token, {**ortak, "text": mesaj_html, "parse_mode": "HTML"})
            if r.ok:
                return True
            print(f"Telegram hatası: {r.status_code} {r.text[:200]}", file=sys.stderr)
            if r.status_code != 400:  # 400 = biçim hatası; düz metinle tekrar denenir
                return False
        # Çok uzun ya da HTML'i reddedilen mesaj: etiketsiz düz metin olarak gönder
        r = _telegram_istek(token, {**ortak, "text": duz_metin(mesaj_html)[:4000]})
        if r.ok:
            return True
        print(f"Telegram hatası (düz metin): {r.status_code} {r.text[:200]}", file=sys.stderr)
    except requests.RequestException as hata:
        print(f"Telegram'a ulaşılamadı: {type(hata).__name__}", file=sys.stderr)
    return False


def eposta_gonder(konu: str, govde_html: str) -> bool | None:
    """Gönderildiyse True, gönderilemediyse False, e-posta ayarlanmamışsa None döndürür."""
    # Telefondan yapıştırırken eklenen boşluk/satır sonlarını temizle
    adres = (os.environ.get("EMAIL_ADRES") or "").strip()
    sifre = re.sub(r"\s+", "", os.environ.get("EMAIL_UYGULAMA_SIFRESI") or "")
    if not (adres and sifre):
        return None
    alici = (os.environ.get("EMAIL_ALICI") or "").strip() or adres
    msg = MIMEText(govde_html, "html", "utf-8")
    msg["Subject"], msg["From"], msg["To"] = konu, adres, alici
    sunucu = os.environ.get("SMTP_SUNUCU", "smtp.gmail.com")
    alicilar = [a.strip() for a in alici.split(",")]
    try:
        try:
            with smtplib.SMTP_SSL(sunucu, 465, timeout=30) as s:
                s.login(adres, sifre)
                s.sendmail(adres, alicilar, msg.as_string())
        except smtplib.SMTPServerDisconnected:
            # Bazı ağlarda 465 portu kesilir; 587 + STARTTLS ile tekrar dene
            with smtplib.SMTP(sunucu, 587, timeout=30) as s:
                s.starttls()
                s.login(adres, sifre)
                s.sendmail(adres, alicilar, msg.as_string())
        return True
    except (smtplib.SMTPException, OSError) as hata:  # gizli değerler yazdırılmaz
        print(f"E-posta gönderilemedi: {type(hata).__name__}: {str(hata)[:200]}", file=sys.stderr)
        return False


def hepsini_gonder(mesajlar: list[str], konu: str) -> tuple[bool, bool]:
    """Mesajları tüm kanallardan gönderir; (hepsi_ulasti, bir_kanal_bozuk) döndürür.

    Bir mesaj en az bir kanaldan gittiyse ulaşmış sayılır (e-posta tüm mesajları tek
    seferde taşır, Telegram her birini ayrı gönderir).
    """
    if not mesajlar:
        return True, False
    tg = []
    for m in mesajlar:
        tg.append(telegram_gonder(m))
        time.sleep(1)
    ep = eposta_gonder(konu, "<br><br>".join(m.replace("\n", "<br>") for m in mesajlar))
    ulasti = all(t is True or ep is True for t in tg)
    bozuk = ep is False or any(t is False for t in tg)
    return ulasti, bozuk


def eposta_kontrol() -> None:
    """Gizli değerleri göstermeden biçimlerini kontrol eder."""
    adres = (os.environ.get("EMAIL_ADRES") or "").strip()
    sifre = re.sub(r"\s+", "", os.environ.get("EMAIL_UYGULAMA_SIFRESI") or "")
    print(f"E-posta adresi: {'var' if adres else 'YOK'}, '@' içeriyor: {'@' in adres}, "
          f"gmail.com ile bitiyor: {adres.lower().endswith('@gmail.com')}, "
          f"yalnızca ASCII: {adres.isascii()}")
    print(f"Uygulama şifresi: uzunluk {len(sifre)} (16 olmalı), yalnızca harf: {sifre.isalpha()}, "
          f"yalnızca ASCII: {sifre.isascii()}")
    if not (adres and sifre):
        return
    # Hangi aşamada sorun olduğunu bul (gizli değerler yazdırılmaz)
    for yontem in ("PLAIN", "LOGIN"):
        try:
            with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as s:
                kod, _ = s.ehlo()
                print(f"[{yontem}] EHLO: {kod}, desteklenen: {s.esmtp_features.get('auth', '').strip()}")
                s.user, s.password = adres, sifre
                fonk = s.auth_plain if yontem == "PLAIN" else s.auth_login
                s.auth(yontem, fonk, initial_response_ok=False)
                print(f"[{yontem}] GİRİŞ BAŞARILI")
                return
        except smtplib.SMTPResponseException as h:
            print(f"[{yontem}] Gmail yanıtı: {h.smtp_code} {h.smtp_error.decode(errors='replace')[:200]}")
        except Exception as h:
            print(f"[{yontem}] Hata: {type(h).__name__}: {h}")


def kalan_gun_yazisi(son: dt.date, bugun: dt.date) -> str:
    kalan = (son - bugun).days
    if kalan < 0:
        return "süresi geçti"
    return "bugün son gün!" if kalan == 0 else f"{kalan} gün kaldı"


def ilan_mesaji(ilan: Ilan, sonuc: Sonuc, son: dt.date | None = None, hesaplandi: bool = False,
                bugun: dt.date | None = None) -> str:
    e = html.escape
    if sonuc.iptal or sonuc.duzeltme:
        baslik = "❌ <b>İPTAL İLANI" if sonuc.iptal else "✏️ <b>DÜZELTME İLANI"
        aciklama = ("Daha önce yayımlanan bir ilandaki şu kadro(lar) iptal edildi:" if sonuc.iptal
                    else "Daha önce yayımlanan bir ilanda şu kadro(lar) için düzeltme yapıldı:")
        return "\n".join([f"{baslik} — {e(ilan.kurum)}</b>",
                          f"📅 Resmî Gazete: {e(ilan.tarih)}", aciklama]
                         + [f"• {e(x)}" for x in sonuc.satirlar[:6]]
                         + [f'🔗 <a href="{e(ilan.url)}">İlanı aç</a>'])
    parcalar = [f"🏛️ <b>{e(ilan.kurum)}</b> — kamu personel alımı" if ilan.kaynak == "kamu"
                else f"🎓 <b>{e(ilan.kurum)}</b> — Arş. Gör. ilanı",
                f"📅 Resmî Gazete: {e(ilan.tarih)}"]
    if son:
        not_ = " (yayım tarihinden hesaplandı, ilandan teyit edin)" if hesaplandi else ""
        parcalar.append(f"⏰ <b>Son başvuru: {son:%d.%m.%Y}</b> — "
                        f"{kalan_gun_yazisi(son, bugun or dt.date.today())}{e(not_)}")
    else:
        parcalar.append("⏰ Son başvuru tarihi okunamadı, ilandan kontrol edin.")
    for satir in sonuc.satirlar[:6]:
        parcalar.append(f"• {e(satir)}")
    if len(sonuc.satirlar) > 6:
        parcalar.append(f"… ve {len(sonuc.satirlar) - 6} kadro daha")
    parcalar.append(f'🔗 <a href="{e(ilan.url)}">İlanı aç</a>')
    return "\n".join(parcalar)


def hatirlatma_mesaji(h: dict, bugun: dt.date) -> str:
    e = html.escape
    son = dt.date.fromisoformat(h["son"])
    return (f"⏰ <b>HATIRLATMA: Son başvuruya {kalan_gun_yazisi(son, bugun)}</b>\n"
            + (f"🏛️ {e(h['kurum'])} — kamu personel alımı\n" if h.get("kaynak") == "kamu"
               else f"🎓 {e(h['kurum'])} — Arş. Gör. ilanı\n")
            + f"Son başvuru: {son:%d.%m.%Y}\n"
            f'🔗 <a href="{e(h["url"])}">İlanı aç</a>')


def okunamayan_mesaji(ilanlar: list[Ilan]) -> str:
    e = html.escape
    satirlar = ["⚠️ <b>Metni okunamayan üniversite ilanları</b> (resim olarak yüklenmiş; "
                "Arş. Gör. kadrosu olup olmadığını kendiniz kontrol edin):"]
    satirlar += [f'• <a href="{e(i.url)}">{e(i.kurum)}</a> ({e(i.tarih)})' for i in ilanlar]
    return "\n".join(satirlar)


# ----------------------------------------------------------------- haftalık özet

_GUNLER = ["pazartesi", "sali", "carsamba", "persembe", "cuma", "cumartesi", "pazar"]
OZET_AZAMI_KARAKTER = 3900  # Telegram mesajı 4000 karakteri geçemez


def ozet_gunu(ayar: dict) -> int | None:
    """Ayardaki gün adını haftanın gününe (0=pazartesi) çevirir; kapalıysa None."""
    deger = ayar.get("haftalik_ozet_gunu", "pazar")
    if deger in (None, False, 0):
        return None
    n = normalize(str(deger))
    return _GUNLER.index(n) if n in _GUNLER else None


def ozet_zamani_mi(ayar: dict, durum: dict, bugun: dt.date) -> bool:
    gun = ozet_gunu(ayar)
    if gun is None:
        return False
    son = durum.get("son_ozet")
    if son == bugun.isoformat():
        return False  # aynı gün ikinci kez gönderilmez (günde 3 çalışma var)
    if bugun.weekday() == gun:
        return True
    # O gün çalışma atlandıysa (GitHub gecikmesi vb.) bir sonraki çalışmada gönder
    return bool(son) and (bugun - dt.date.fromisoformat(son)).days >= 7


def _liste(satirlar: list[str], sinir: int) -> list[str]:
    if len(satirlar) <= sinir:
        return satirlar
    return satirlar[:sinir] + [f"… ve {len(satirlar) - sinir} ilan daha"]


def haftalik_ozet_mesaji(durum: dict, bugun: dt.date) -> str:
    # Mesaj Telegram sınırına sığana kadar listeleri kısalt (HTML etiketi ortadan kesilmesin)
    for sinir in (15, 10, 7, 5, 3, 1):
        mesaj = _ozet_olustur(durum, bugun, sinir)
        if len(mesaj) <= OZET_AZAMI_KARAKTER:
            break
    return mesaj


def _ozet_olustur(durum: dict, bugun: dt.date, sinir: int) -> str:
    e = html.escape
    hafta = durum.get("hafta", {})
    bas = hafta.get("baslangic") or durum.get("son_ozet") or (bugun - dt.timedelta(days=7)).isoformat()
    bas_t = dt.date.fromisoformat(bas)
    bulunanlar = durum.get("bulunanlar", [])

    def tarih_yazisi(b: dict) -> str:
        if not b.get("son"):
            return "son başvuru tarihi okunamadı"
        son = dt.date.fromisoformat(b["son"])
        return f"son başvuru {son:%d.%m.%Y} ({kalan_gun_yazisi(son, bugun)})"

    def baglanti(b: dict) -> str:
        return f'<a href="{e(b["url"])}">{e(b["kurum"])}</a>'

    p = [f"📊 <b>HAFTALIK ÖZET</b> ({bas_t:%d.%m}–{bugun:%d.%m.%Y})",
         f"Taranan yeni ilan: {hafta.get('taranan', 0)} · "
         f"bölümlerinize uyan: {hafta.get('eslesen', 0)} · okunamayan: {hafta.get('okunamayan', 0)}"]

    yeni = [b for b in bulunanlar if not b.get("ozette")]
    if yeni:
        p += ["", "🎓 <b>Bu hafta bulunan ilanlar</b>"]
        etiket = {"iptal": "❌ İPTAL — ", "duzeltme": "✏️ DÜZELTME — "}
        p += _liste([f"• {etiket.get(b.get('tur'), '')}{'🏛️ ' if b.get('kaynak') == 'kamu' else ''}"
                     f"{baglanti(b)} (RG {e(b['tarih'])})"
                     + ("" if b.get("tur") in etiket else f" — {tarih_yazisi(b)}") for b in yeni], sinir)
    else:
        p += ["", "Bu hafta bölümlerinize uyan yeni ilan çıkmadı. Sistem düzenli çalışıyor ✅"]

    # Başvurusu hâlâ açık olanlar (önceki haftalarda bulunanlar dahil)
    acik = {b["anahtar"]: b for b in durum.get("hatirlatmalar", [])}  # eski kayıtlarla uyum
    acik.update({b["anahtar"]: b for b in bulunanlar if b.get("tur", "ilan") == "ilan" and b.get("son")})
    acik_liste = sorted((b for b in acik.values() if dt.date.fromisoformat(b["son"]) >= bugun),
                        key=lambda b: b["son"])
    if acik_liste:
        p += ["", "⏰ <b>Başvurusu açık olanlar</b> (son tarihe göre)"]
        p += _liste([f"• {dt.date.fromisoformat(b['son']):%d.%m} — {baglanti(b)} "
                     f"({kalan_gun_yazisi(dt.date.fromisoformat(b['son']), bugun)})" for b in acik_liste], sinir)

    otuz_gun = (bugun - dt.timedelta(days=30)).isoformat()
    tarihsiz = [b for b in bulunanlar if b.get("tur", "ilan") == "ilan" and not b.get("son")
                and b.get("bulundu", "") >= otuz_gun]
    if tarihsiz:
        p += ["", "❓ <b>Son başvuru tarihi okunamayanlar</b> (son 30 gün; ilandan kontrol edin)"]
        p += _liste([f"• {baglanti(b)} (RG {e(b['tarih'])})" for b in tarihsiz], sinir)
    return "\n".join(p)


def ozet_sonrasi_temizle(durum: dict, bugun: dt.date) -> None:
    for b in durum.get("bulunanlar", []):
        b["ozette"] = True
    durum["son_ozet"] = bugun.isoformat()
    durum["hafta"] = {"baslangic": (bugun + dt.timedelta(days=1)).isoformat(),
                      "taranan": 0, "eslesen": 0, "okunamayan": 0}


def bulunanlari_buda(durum: dict, bugun: dt.date) -> None:
    """60 günden eski ve başvurusu kapanmış (ya da tarihi bilinmeyen) kayıtları siler."""
    sinir = (bugun - dt.timedelta(days=60)).isoformat()
    durum["bulunanlar"] = [b for b in durum.get("bulunanlar", [])
                           if b.get("bulundu", "") >= sinir or (b.get("son") and b["son"] >= bugun.isoformat())]


# ----------------------------------------------------------------- ana akış

def durum_oku() -> dict:
    if DURUM_DOSYASI.exists():
        return json.loads(DURUM_DOSYASI.read_text(encoding="utf-8"))
    return {"gorulen": []}


def durum_yaz(durum: dict) -> None:
    durum["gorulen"] = durum["gorulen"][-5000:]
    DURUM_DOSYASI.write_text(json.dumps(durum, ensure_ascii=False, indent=1), encoding="utf-8")


def kanal_var() -> bool:
    return bool((os.environ.get("TELEGRAM_BOT_TOKEN") and os.environ.get("TELEGRAM_CHAT_ID"))
                or (os.environ.get("EMAIL_ADRES") and os.environ.get("EMAIL_UYGULAMA_SIFRESI")))


def calistir(deneme: bool = False, bugun: dt.date | None = None, ozet_zorla: bool = False) -> int:
    if not deneme and not kanal_var():
        # Kanal kurulmadan ilanlar "görüldü" sayılırsa, kurulumdan sonra bildirilmezler.
        print("UYARI: Telegram veya e-posta ayarlanmamış; deneme modunda çalışılıyor, hiçbir şey kaydedilmiyor.")
        deneme = True
    ayar = yaml.safe_load(AYAR_DOSYASI.read_text(encoding="utf-8"))
    durum = durum_oku()
    ilk_calisma = not durum["gorulen"]
    # Deneme modu hiçbir şey kaydetmez; son günlerin tüm ilanlarını gösterir
    gorulen = set() if deneme else set(durum["gorulen"])
    bugun = bugun or dt.datetime.now(dt.timezone(dt.timedelta(hours=3))).date()

    yeniler: list[Ilan] = []
    kamu = bool(ayar.get("kamu_ilanlari", False))
    taranan = set() if deneme else set(durum.get("taranan_gunler", []))
    for geri in range(int(ayar.get("gun_sayisi", 7))):
        gun = bugun - dt.timedelta(days=geri)
        # Kamu taraması sonradan açılırsa eski günler bir kez de kamu ilanları için taransın
        gun_anahtari = gun.isoformat() + ("+kamu" if kamu else "")
        if geri >= 2 and gun_anahtari in taranan:
            continue  # eski günler bir kez tam tarandıysa tekrar indirilmez
        ilanlar = cesitli_ilanlar(gun, kamu)
        kamu_sayisi = sum(i.kaynak == "kamu" for i in ilanlar)
        print(f"{gun:%d.%m.%Y}: {len(ilanlar) - kamu_sayisi} üniversite ilanı"
              + (f", {kamu_sayisi} kamu kurumu ilanı" if kamu else ""))
        for ilan in ilanlar:
            if ilan.anahtar not in gorulen:
                yeniler.append(ilan)
                gorulen.add(ilan.anahtar)
        taranan.add(gun_anahtari)
    sinir = (bugun - dt.timedelta(days=30)).isoformat()
    durum["taranan_gunler"] = sorted(g for g in taranan if g >= sinir)
    print(f"{len(yeniler)} yeni ilan bulundu.")

    mesajlar, okunamayan = [], []
    hafta = durum.setdefault("hafta", {"baslangic": durum.get("son_ozet") or bugun.isoformat(),
                                       "taranan": 0, "eslesen": 0, "okunamayan": 0})
    bulunanlar = durum.setdefault("bulunanlar", [])
    for sira, ilan in enumerate(yeniler, 1):
        print(f"  [{sira}/{len(yeniler)}] {ilan.kurum} ({ilan.anahtar})")
        try:
            metin = ilan_metni(ilan)
        except Exception as hata:  # tek bir bozuk PDF tüm çalışmayı durdurmasın
            print(f"Okunamadı ({ilan.anahtar}): {hata}", file=sys.stderr)
            metin = ""
        sonuc = eslestir_kamu(metin, ayar) if ilan.kaynak == "kamu" else eslestir(metin, ayar)
        hafta["taranan"] += 1
        kayit = {"anahtar": ilan.anahtar, "kurum": ilan.kurum, "url": ilan.url, "tarih": ilan.tarih,
                 "bulundu": bugun.isoformat(), "son": None, "ozette": False, "kaynak": ilan.kaynak}
        if sonuc.eslesti:
            hafta["eslesen"] += 1
        if sonuc.eslesti and (sonuc.iptal or sonuc.duzeltme):
            mesajlar.append(ilan_mesaji(ilan, sonuc))
            bulunanlar.append({**kayit, "tur": "iptal" if sonuc.iptal else "duzeltme"})
        elif sonuc.eslesti:
            yayim = dt.datetime.strptime(ilan.tarih, "%d.%m.%Y").date()
            son, hesaplandi = son_basvuru_tarihi(metin, yayim, " ".join(sonuc.satirlar))
            mesajlar.append(ilan_mesaji(ilan, sonuc, son, hesaplandi, bugun))
            bulunanlar.append({**kayit, "tur": "ilan", "son": son.isoformat() if son else None})
            if son:
                durum.setdefault("hatirlatmalar", []).append(
                    {"anahtar": ilan.anahtar, "kurum": ilan.kurum, "url": ilan.url,
                     "son": son.isoformat(), "gonderildi": False, "kaynak": ilan.kaynak})
        elif sonuc.okunamadi and ilan.kaynak == "universite":
            # Okunamayan kamu ilanları bildirilmez: çoğu ilgisiz (ihale, yönetmelik vb.) olur
            okunamayan.append(ilan)
            hafta["okunamayan"] += 1
        durum["gorulen"].append(ilan.anahtar)
        time.sleep(0.5)

    print(f"{len(mesajlar)} ilan bölüm filtrenize uydu, {len(okunamayan)} ilan okunamadı.")
    if ilk_calisma and len(mesajlar) > ILK_CALISMA_SINIRI:
        fazla = len(mesajlar) - ILK_CALISMA_SINIRI
        mesajlar = mesajlar[:ILK_CALISMA_SINIRI] + [f"… ve {fazla} ilan daha (ilk tarama)."]
    # Son başvuru hatırlatmaları
    kac_gun = int(ayar.get("hatirlatma_gun", 3))
    kalanlar = []
    for h in durum.get("hatirlatmalar", []):
        kalan = (dt.date.fromisoformat(h["son"]) - bugun).days
        if kalan < 0:
            continue  # süresi geçenleri sil
        if not h["gonderildi"] and kalan <= kac_gun and kac_gun > 0:
            mesajlar.append(hatirlatma_mesaji(h, bugun))
            h["gonderildi"] = True
        kalanlar.append(h)
    durum["hatirlatmalar"] = kalanlar

    if okunamayan and ayar.get("okunamayanlari_bildir", True):
        mesajlar.append(okunamayan_mesaji(okunamayan))

    ozet = None
    if ozet_zorla or ozet_zamani_mi(ayar, durum, bugun):
        ozet = haftalik_ozet_mesaji(durum, bugun)
        ozet_sonrasi_temizle(durum, bugun)
    bulunanlari_buda(durum, bugun)

    if deneme:
        for m in mesajlar + ([ozet] if ozet else []):
            print("-" * 60 + "\n" + duz_metin(m))
        return 0

    konu = "Yeni Arş. Gör. ilanları"
    if any(m.startswith("🏛️") for m in mesajlar):
        konu = "Yeni Arş. Gör. / kamu personel ilanları"
    if mesajlar and all(m.startswith("⏰ <b>HATIRLATMA") for m in mesajlar):
        konu = "Hatırlatma: Arş. Gör. son başvuru yaklaşıyor"
    ulasti, bozuk = hepsini_gonder(mesajlar, konu)
    if ozet:
        ozet_ulasti, ozet_bozuk = hepsini_gonder([ozet], "Haftalık özet: Arş. Gör. ve kamu ilanları" if kamu
                                                else "Haftalık özet: Arş. Gör. ilanları")
        ulasti, bozuk = ulasti and ozet_ulasti, bozuk or ozet_bozuk

    if not ulasti:
        # Hiçbir kanaldan ulaşmayan mesaj var: hiçbir şey kaydedilmez, bir sonraki
        # çalışma her şeyi yeniden dener (bazı mesajlar iki kez gelebilir, ama ilan kaçmaz).
        print("HATA: Bazı bildirimler hiçbir kanaldan gönderilemedi. İlanlar kaydedilmedi; "
              "bir sonraki çalışmada yeniden denenecek.", file=sys.stderr)
        return 1
    durum_yaz(durum)
    if bozuk:
        print("UYARI: Kanallardan biri çalışmıyor (bildirimler diğer kanaldan ulaştı). "
              "Yukarıdaki hata satırlarına bakın.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--deneme", action="store_true")
    p.add_argument("--test-bildirimi", action="store_true")
    p.add_argument("--haftalik-ozet", action="store_true")
    a = p.parse_args()
    if a.test_bildirimi:
        eposta_kontrol()
        tg = telegram_gonder("✅ Arş. Gör. ilan takip sistemi çalışıyor. Bildirimler bu sohbete gelecek.")
        ep = eposta_gonder("Arş. Gör. ilan takip - test", "✅ Sistem çalışıyor. Bildirimler bu adrese gelecek.")
        durumu = {True: "gönderildi", False: "GÖNDERİLEMEDİ", None: "ayarlanmamış"}
        print(f"Telegram: {durumu[tg]}, e-posta: {durumu[ep]}")
        sys.exit(1 if False in (tg, ep) or (tg is None and ep is None) else 0)
    sys.exit(calistir(deneme=a.deneme, ozet_zorla=a.haftalik_ozet))
