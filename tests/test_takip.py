import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import takip  # noqa: E402

AYAR = {
    "unvan_ifadeleri": ["araştırma görevlisi", "arş. gör", "arş.gör"],
    "bolumler": ["tarla bitkileri", "bitki koruma", "zootekni"],
    "okunamayanlari_bildir": True,
}

DOLGU = "<p>" + "Adayların başvuru belgelerini süresi içinde teslim etmeleri gerekmektedir. " * 4 + "</p>"

ZIRAAT_TABLO = DOLGU + """
<table>
<tr><th>Fakülte</th><th>Bölüm</th><th>Anabilim Dalı</th><th>Unvan</th><th>Adet</th></tr>
<tr><td>Ziraat Fakültesi</td><td>TARLA BİTKİLERİ</td><td>Çayır Mera</td><td>ARŞ. GÖR.</td><td>1</td></tr>
<tr><td>Mühendislik Fakültesi</td><td>Makine</td><td>Mekanik</td><td>Araştırma Görevlisi</td><td>2</td></tr>
<tr><td>Ziraat Fakültesi</td><td>Zootekni</td><td>Hayvan Besleme</td><td>Profesör</td><td>1</td></tr>
</table>"""

BASKA_ALAN = DOLGU + """
<table>
<tr><td>Tıp Fakültesi</td><td>Dahiliye</td><td>Araştırma Görevlisi</td><td>3</td></tr>
<tr><td>Ziraat Fakültesi</td><td>Zootekni</td><td>Profesör</td><td>1</td></tr>
</table>"""


class NormalizeTest(unittest.TestCase):
    def test_turkce_harfler(self):
        self.assertEqual(takip.normalize("TARLA BİTKİLERİ"), "tarla bitkileri")
        self.assertEqual(takip.normalize("ARAŞTIRMA  GÖREVLİSİ"), "arastirma gorevlisi")
        self.assertEqual(takip.normalize("Arş. Gör."), "ars. gor.")


class EslestirTest(unittest.TestCase):
    def test_ziraat_ars_gor_satiri_bulunur(self):
        s = takip.eslestir(ZIRAAT_TABLO, AYAR)
        self.assertTrue(s.eslesti)
        self.assertEqual(len(s.satirlar), 1)
        self.assertIn("TARLA BİTKİLERİ", s.satirlar[0])

    def test_bolum_sadece_profesor_kadrosundaysa_eslesmez(self):
        self.assertFalse(takip.eslestir(BASKA_ALAN, AYAR).eslesti)

    def test_okunamayan_icerik(self):
        s = takip.eslestir('<p><img src="ilan.jpg"></p>', AYAR)
        self.assertTrue(s.eslesti)
        self.assertTrue(s.okunamadi)
        s2 = takip.eslestir("", {**AYAR, "okunamayanlari_bildir": False})
        self.assertFalse(s2.eslesti)

    def test_tablosuz_metin(self):
        metin = DOLGU + "<p>Fakültemiz Bitki Koruma Bölümüne Araştırma Görevlisi alınacaktır.</p>"
        s = takip.eslestir(metin, AYAR)
        self.assertTrue(s.eslesti)


class AkisTest(unittest.TestCase):
    """ilan.gov.tr ve bildirim servisleri taklit edilerek uçtan uca akış."""

    def setUp(self):
        self.tmp = Path(self.id().split(".")[-1] + "_durum.json")
        self.addCleanup(lambda: self.tmp.unlink(missing_ok=True))

    def _calistir(self):
        ilanlar = [
            {"id": 1, "title": "A Üniversitesi Arş. Gör. ilanı", "advertiserName": "A Üniversitesi",
             "urlStr": "/ilan/1/a", "publishStartDate": "2026-12-01T00:00:00"},
            {"id": 2, "title": "B Üniversitesi Arş. Gör. ilanı", "advertiserName": "B Üniversitesi",
             "urlStr": "/ilan/2/b", "publishStartDate": "2026-12-02T00:00:00"},
        ]
        detaylar = {1: {"content": ZIRAAT_TABLO}, 2: {"content": BASKA_ALAN}}
        with mock.patch.object(takip, "DURUM_DOSYASI", self.tmp), \
             mock.patch.object(takip, "ilanlari_ara", return_value=ilanlar), \
             mock.patch.object(takip, "ilan_detayi", side_effect=lambda i: detaylar[i]), \
             mock.patch.object(takip, "telegram_gonder") as tg, \
             mock.patch.object(takip, "eposta_gonder") as ep, \
             mock.patch.object(takip.time, "sleep"):
            takip.calistir()
        return tg, ep

    def test_yalnizca_uyan_ilan_bir_kez_bildirilir(self):
        tg, ep = self._calistir()
        self.assertEqual(tg.call_count, 1)
        self.assertIn("A Üniversitesi", tg.call_args[0][0])
        self.assertIn("https://www.ilan.gov.tr/ilan/1/a", tg.call_args[0][0])
        self.assertEqual(ep.call_count, 1)
        self.assertEqual(sorted(json.loads(self.tmp.read_text())["gorulen"]), ["1", "2"])

        tg2, ep2 = self._calistir()  # ikinci çalışma: tekrar bildirim yok
        self.assertEqual(tg2.call_count, 0)
        self.assertEqual(ep2.call_count, 0)


if __name__ == "__main__":
    unittest.main()
