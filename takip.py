"""Araştırma görevlisi kadro ilanlarını ilan.gov.tr'den takip eder,
seçilen bölümlere uyan yeni ilanları Telegram ve/veya e-posta ile bildirir.

Kullanım:
    python takip.py            # normal çalışma
    python takip.py --deneme   # bildirim göndermez, sonuçları ekrana yazar
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import smtplib
import sys
import time
from dataclasses import dataclass, field
from email.mime.text import MIMEText
from pathlib import Path

import requests
import yaml
from bs4 import BeautifulSoup

KOK = Path(__file__).resolve().parent
AYAR_DOSYASI = KOK / "ayarlar.yaml"
DURUM_DOSYASI = KOK / "gorulen_ilanlar.json"

API = "https://www.ilan.gov.tr/api/api/services/app"
SITE = "https://www.ilan.gov.tr"
HEADERS = {
    "Content-Type": "application/json-patch+json",
    "Accept": "application/json",
    "User-Agent": "arsgor-ilan-takip/1.0 (kisisel ilan bildirim betigi)",
}
SAYFA_BOYU = 50
ILK_CALISMA_SINIRI = 20  # ilk çalışmada en fazla bu kadar ilan bildirilir


# ----------------------------------------------------------------- metin

_TR = str.maketrans({"ç": "c", "ğ": "g", "ı": "i", "ö": "o", "ş": "s", "ü": "u",
                     "â": "a", "î": "i", "û": "u"})


def normalize(metin: str) -> str:
    """Türkçe büyük/küçük harf ve aksan farklarını yok sayarak karşılaştırma için sadeleştirir."""
    metin = metin.replace("İ", "i").replace("I", "ı").lower().translate(_TR)
    return re.sub(r"\s+", " ", metin).strip()


def satirlara_ayir(icerik_html: str) -> list[str]:
    """İlan HTML'ini anlamlı satırlara böler: tablo satırları + paragraflar."""
    if not icerik_html:
        return []
    soup = BeautifulSoup(icerik_html, "html.parser")
    satirlar = []
    for tr in soup.find_all("tr"):
        hucreler = [c.get_text(" ", strip=True) for c in tr.find_all(["td", "th"])]
        metin = " | ".join(h for h in hucreler if h)
        if metin:
            satirlar.append(metin)
        tr.decompose()
    for br in soup.find_all("br"):
        br.replace_with("\n")
    for parca in soup.get_text("\n").split("\n"):
        parca = parca.strip()
        if parca:
            satirlar.append(parca)
    return satirlar


# ----------------------------------------------------------------- eşleştirme

@dataclass
class Sonuc:
    eslesti: bool
    okunamadi: bool = False
    satirlar: list[str] = field(default_factory=list)


def eslestir(icerik_html: str, ayar: dict) -> Sonuc:
    unvanlar = [normalize(u) for u in ayar["unvan_ifadeleri"]]
    bolumler = [normalize(b) for b in ayar["bolumler"]]
    satirlar = satirlara_ayir(icerik_html)
    duz_metin = normalize(" ".join(satirlar))

    if len(duz_metin) < 150:  # içerik resim/PDF olabilir
        return Sonuc(eslesti=bool(ayar.get("okunamayanlari_bildir", True)), okunamadi=True)

    bulunan = []
    for satir in satirlar:
        n = normalize(satir)
        if any(u in n for u in unvanlar) and any(b in n for b in bolumler):
            bulunan.append(satir)
    if bulunan:
        return Sonuc(True, satirlar=bulunan)

    # Tablosuz ilanlarda: Arş. Gör. ilanı olup metinde bölüm geçiyor mu?
    # (Tablo varsa satır bazlı kontrol yeterlidir; aksi halde başka unvanın
    #  satırındaki bölüm adı yanlış eşleşmeye yol açar.)
    tablolu = "<tr" in icerik_html.lower()
    if not tablolu and any(u in duz_metin for u in unvanlar):
        gecen = [b for b in ayar["bolumler"] if normalize(b) in duz_metin]
        if gecen:
            return Sonuc(True, satirlar=[f"Metinde geçen bölüm(ler): {', '.join(gecen)}"])
    return Sonuc(False)


# ----------------------------------------------------------------- ilan.gov.tr

def ilanlari_ara(ifade: str, sayfa_sayisi: int) -> list[dict]:
    ilanlar = []
    for sayfa in range(sayfa_sayisi):
        govde = {"keys": {"q": [ifade]}, "skipCount": sayfa * SAYFA_BOYU,
                 "maxResultCount": SAYFA_BOYU}
        r = requests.post(f"{API}/Ad/AdsByFilter", json=govde, headers=HEADERS, timeout=30)
        r.raise_for_status()
        sonuc = r.json().get("result") or {}
        parca = sonuc.get("ads") or []
        ilanlar.extend(parca)
        if len(parca) < SAYFA_BOYU:
            break
        time.sleep(1)
    return ilanlar


def ilan_detayi(ilan_id) -> dict:
    r = requests.get(f"{API}/AdDetail/GetAdDetail", params={"id": ilan_id},
                     headers=HEADERS, timeout=30)
    r.raise_for_status()
    return r.json().get("result") or {}


def ilan_linki(ilan: dict) -> str:
    url = ilan.get("urlStr") or ""
    if url.startswith("http"):
        return url
    return SITE + (url if url.startswith("/") else "/" + url) if url else SITE


# ----------------------------------------------------------------- bildirim

def telegram_gonder(mesaj_html: str) -> None:
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID")
    if not (token and chat_id):
        return
    r = requests.post(f"https://api.telegram.org/bot{token}/sendMessage", timeout=30, data={
        "chat_id": chat_id, "text": mesaj_html[:4000], "parse_mode": "HTML",
        "disable_web_page_preview": "true"})
    if not r.ok:
        print(f"Telegram hatası: {r.status_code} {r.text[:200]}", file=sys.stderr)


def eposta_gonder(konu: str, govde_html: str) -> None:
    adres = os.environ.get("EMAIL_ADRES")
    sifre = os.environ.get("EMAIL_UYGULAMA_SIFRESI")
    if not (adres and sifre):
        return
    alici = os.environ.get("EMAIL_ALICI") or adres
    msg = MIMEText(govde_html, "html", "utf-8")
    msg["Subject"], msg["From"], msg["To"] = konu, adres, alici
    sunucu = os.environ.get("SMTP_SUNUCU", "smtp.gmail.com")
    with smtplib.SMTP_SSL(sunucu, 465, timeout=30) as s:
        s.login(adres, sifre)
        s.sendmail(adres, [a.strip() for a in alici.split(",")], msg.as_string())


def ilan_mesaji(ilan: dict, detay: dict, sonuc: Sonuc) -> str:
    e = html.escape
    kurum = detay.get("advertiserName") or ilan.get("advertiserName") or ""
    baslik = detay.get("title") or ilan.get("title") or ""
    sehir = ilan.get("addressCityName") or ""
    tarih = (ilan.get("publishStartDate") or "")[:10]
    parcalar = [f"🎓 <b>{e(baslik)}</b>", f"🏛 {e(kurum)}" + (f" — {e(sehir)}" if sehir else "")]
    if tarih:
        parcalar.append(f"📅 Yayın: {e(tarih)}")
    if sonuc.okunamadi:
        parcalar.append("⚠️ Bölüm bilgisi okunamadı (ilan resim/PDF olabilir), lütfen kontrol edin.")
    for satir in sonuc.satirlar[:5]:
        parcalar.append(f"• {e(satir[:300])}")
    parcalar.append(f'🔗 <a href="{e(ilan_linki(ilan))}">İlanı aç</a>')
    return "\n".join(parcalar)


# ----------------------------------------------------------------- ana akış

def durum_oku() -> dict:
    if DURUM_DOSYASI.exists():
        return json.loads(DURUM_DOSYASI.read_text(encoding="utf-8"))
    return {"gorulen": []}


def durum_yaz(durum: dict) -> None:
    durum["gorulen"] = durum["gorulen"][-5000:]
    DURUM_DOSYASI.write_text(json.dumps(durum, ensure_ascii=False, indent=1), encoding="utf-8")


def calistir(deneme: bool = False) -> int:
    ayar = yaml.safe_load(AYAR_DOSYASI.read_text(encoding="utf-8"))
    durum = durum_oku()
    ilk_calisma = not durum["gorulen"]
    gorulen = set(map(str, durum["gorulen"]))

    adaylar: dict[str, dict] = {}
    for ifade in ayar["arama_ifadeleri"]:
        for ilan in ilanlari_ara(ifade, int(ayar.get("sayfa_sayisi", 3))):
            if ilan.get("id") is not None:
                adaylar.setdefault(str(ilan["id"]), ilan)
    yeniler = [i for k, i in adaylar.items() if k not in gorulen]
    print(f"{len(adaylar)} ilan bulundu, {len(yeniler)} tanesi yeni.")

    mesajlar = []
    for ilan in yeniler:
        try:
            detay = ilan_detayi(ilan["id"])
        except requests.RequestException as hata:
            print(f"Detay alınamadı ({ilan['id']}): {hata}", file=sys.stderr)
            continue  # görüldü sayma; sonraki çalışmada tekrar denenir
        sonuc = eslestir(detay.get("content") or "", ayar)
        if sonuc.eslesti:
            mesajlar.append(ilan_mesaji(ilan, detay, sonuc))
        durum["gorulen"].append(str(ilan["id"]))
        time.sleep(0.5)

    print(f"{len(mesajlar)} ilan bölüm filtrenize uydu.")
    if ilk_calisma and len(mesajlar) > ILK_CALISMA_SINIRI:
        fazla = len(mesajlar) - ILK_CALISMA_SINIRI
        mesajlar = mesajlar[:ILK_CALISMA_SINIRI]
        mesajlar.append(f"… ve {fazla} ilan daha (ilk tarama). Sonraki bildirimler yalnızca yeni ilanlar olacak.")

    if deneme:
        for m in mesajlar:
            print("-" * 60 + "\n" + re.sub(r"<[^>]+>", "", m))
        return 0

    for m in mesajlar:
        telegram_gonder(m)
        time.sleep(1)
    if mesajlar:
        govde = "<br><br>".join(m.replace("\n", "<br>") for m in mesajlar)
        eposta_gonder(f"{len(mesajlar)} yeni Arş. Gör. ilanı", govde)
    durum_yaz(durum)
    return 0


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--deneme", action="store_true", help="Bildirim göndermeden sonuçları yazdır")
    p.add_argument("--test-bildirimi", action="store_true",
                   help="Telegram/e-posta ayarlarını denemek için tek bir test mesajı gönder")
    a = p.parse_args()
    if a.test_bildirimi:
        telegram_gonder("✅ Arş. Gör. ilan takip sistemi çalışıyor. Bildirimler bu sohbete gelecek.")
        eposta_gonder("Arş. Gör. ilan takip - test", "✅ Sistem çalışıyor. Bildirimler bu adrese gelecek.")
        print("Test bildirimi gönderildi.")
        sys.exit(0)
    sys.exit(calistir(deneme=a.deneme))
