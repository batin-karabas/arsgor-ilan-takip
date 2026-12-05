import datetime as dt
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
    "gun_sayisi": 2,
}

GIRIS = ("Üniversitemizin aşağıda isimleri yazılı birimlerine Öğretim Görevlisi ve "
         "Araştırma Görevlisi alınacaktır. Başvurular 15 gün içinde yapılır.\n") * 3

# Resmî Gazete PDF'inden çıkan metne benzer: kayıtlar ilan koduyla başlar, satırlara taşar.
ZIRAAT_ILANI = GIRIS + """
26-010 Ziraat Fakültesi Bitki Koruma Entomoloji Öğr. Gör. 5 1
Bitki Koruma alanında doktora yapmış olmak.
26-011 Ziraat Fakültesi Tarla Bitkileri Çayır Mera ve Yem
Bitkileri Arş. Gör. 4 1
Ziraat Mühendisliği lisans mezunu olmak.
26-012 Fen Fakültesi Fizik Genel Fizik Arş. Gör. 4 1
Fizik alanında tezli yüksek lisans yapıyor olmak.
"""

BASKA_ALAN = GIRIS + """
26-020 Ziraat Fakültesi Zootekni Hayvan Besleme Öğr. Gör. 5 1
Zootekni alanında doktora yapmış olmak.
26-021 Tıp Fakültesi Dahiliye Arş. Gör. 4 2
Tıp fakültesi mezunu olmak.
26-022 Fen Fakültesi Kimya Arş. Gör. 4 1
"""

CESITLI = """<html><body><p>ÇEŞİTLİ İLÂNLAR</p>
<a href="20261203-4-1.pdf">Bartın Üniversitesi Rektörlüğünden:</a>
<a href="20261203-4-2.pdf">Karayolları Genel Müdürlüğünden:</a>
<a href="20261203-4-3.pdf">Mersin Üniversitesi Rektörlüğünden:</a>
</body></html>"""


class NormalizeTest(unittest.TestCase):
    def test_turkce_harfler(self):
        self.assertEqual(takip.normalize("TARLA BİTKİLERİ"), "tarla bitkileri")
        self.assertEqual(takip.normalize("Arş. Gör."), "ars. gor.")


class EslestirTest(unittest.TestCase):
    def test_ziraat_ars_gor_kaydi_bulunur(self):
        s = takip.eslestir(ZIRAAT_ILANI, AYAR)
        self.assertTrue(s.eslesti)
        self.assertEqual(len(s.satirlar), 1)
        self.assertIn("26-011", s.satirlar[0])

    def test_bolum_baska_unvandaysa_eslesmez(self):
        self.assertFalse(takip.eslestir(BASKA_ALAN, AYAR).eslesti)

    def test_resim_pdf_okunamadi(self):
        s = takip.eslestir("\n\n Sayfa 1 \n", AYAR)
        self.assertFalse(s.eslesti)
        self.assertTrue(s.okunamadi)

    def test_kodsuz_metin(self):
        metin = GIRIS + "Ziraat Fakültesi\nBitki Koruma Bölümü\nArş. Gör. 1 kadro\n" + "Açıklama satırı\n" * 5
        self.assertTrue(takip.eslestir(metin, AYAR).eslesti)


class SiraNoTest(unittest.TestCase):
    # Burdur MAKÜ ilanında görülen biçim: kadrolar 1, 2, 3... sıra numarasıyla başlar
    METIN = GIRIS + """İlan Sıra No Birim Bölüm Program Unvan Adet ALES Şartlar
1 Bucak İşletme Fakültesi İşletme Yönetim ve Organizasyon Araştırma Görevlisi 5 1
Eşit Ağırlık 70 50 İşletme alanında tezli yüksek lisans yapıyor olmak.
2 Mühendislik-Mimarlık Fakültesi Peyzaj Mimarlığı Peyzaj Planlama Araştırma
Görevlisi 5 1 Sayısal 70 50 Peyzaj Mimarlığı Bölümü mezunu olmak.
3 Bucak Emin Gülmez MYO Muhasebe Öğr. Gör. 3 1 Eşit Ağırlık 70
4 Gölhisar Uygulamalı Bilimler YO Arıcılık Öğr. Gör. (Ders Vermekle Görevli) 3 1
Sayısal 70 - Ziraat veya Veteriner Fakültesi mezunu olup Zootekni alanında tezli
yüksek lisans yapmış olmak.
5 Burdur Gıda Tarım ve Hayvancılık MYO Bitkisel Üretim Öğr. Gör. 3 1
"""

    def test_baska_kadronun_unvani_karismaz(self):
        self.assertFalse(takip.eslestir(self.METIN, AYAR).eslesti)

    def test_ayni_kadrodaysa_eslesir(self):
        metin = self.METIN.replace("Arıcılık Öğr. Gör. (Ders Vermekle Görevli)", "Arıcılık Arş. Gör.")
        s = takip.eslestir(metin, AYAR)
        self.assertTrue(s.eslesti)
        self.assertIn("Zootekni", s.satirlar[0])


class SonBasvuruTest(unittest.TestCase):
    Y = dt.date(2026, 12, 3)

    def test_acik_tarih(self):
        self.assertEqual(takip.son_basvuru_tarihi("Son Başvuru Tarihi : 17.12.2026", self.Y),
                         (dt.date(2026, 12, 17), False))

    def test_yayim_tarihi_son_basvuru_sanilmaz(self):
        metin = "İlan Başlama ve Bitiş Tarihi : 03.12.2026-17.12.2026"
        self.assertEqual(takip.son_basvuru_tarihi(metin, self.Y), (dt.date(2026, 12, 17), False))

    def test_yazi_ile_tarih(self):
        self.assertEqual(takip.son_basvuru_tarihi("son başvuru tarihi 18 Aralık 2026", self.Y)[0],
                         dt.date(2026, 12, 18))

    def test_gun_sayisindan_hesap(self):
        for metin in ["yayım tarihinden itibaren 15 gündür",
                      "yayımlandığı tarihten itibaren (ilanın yayımlandığı tarih dahil) 15 (on beş) gündür",
                      "yayım tarihinden itibaren on beşinci günü mesai bitimidir"]:
            self.assertEqual(takip.son_basvuru_tarihi(metin, self.Y), (dt.date(2026, 12, 17), True), metin)

    def test_is_gunu_hesaplanmaz(self):
        self.assertEqual(takip.son_basvuru_tarihi("yayım tarihinden itibaren 10 iş günüdür", self.Y),
                         (None, False))

    def test_iptal_ilani(self):
        s = takip.eslestir("İPTAL İLANI\n" + ZIRAAT_ILANI, AYAR)
        self.assertTrue(s.iptal)
        self.assertIn("İPTAL", takip.ilan_mesaji(takip.Ilan("x", "X Üni", "u", "03.12.2026"), s))


class SayfaTest(unittest.TestCase):
    def test_universite_ilanlari_ayiklanir(self):
        with mock.patch.object(takip, "cesitli_ilanlar_sayfasi",
                               return_value=(takip.RG + "/2026/12/20261203-4.htm", CESITLI)):
            ilanlar = takip.universite_ilanlari(dt.date(2026, 12, 3))
        self.assertEqual([i.anahtar for i in ilanlar], ["20261203-4-1.pdf", "20261203-4-3.pdf"])
        self.assertEqual(ilanlar[0].url, takip.RG + "/2026/12/20261203-4-1.pdf")
        self.assertEqual(ilanlar[0].kurum, "Bartın Üniversitesi Rektörlüğünden")

    def test_kamu_acikken_diger_kurumlar_da_gelir(self):
        with mock.patch.object(takip, "cesitli_ilanlar_sayfasi",
                               return_value=(takip.RG + "/2026/12/20261203-4.htm", CESITLI)):
            ilanlar = takip.cesitli_ilanlar(dt.date(2026, 12, 3), kamu=True)
        self.assertEqual([(i.anahtar, i.kaynak) for i in ilanlar],
                         [("20261203-4-1.pdf", "universite"), ("20261203-4-2.pdf", "kamu"),
                          ("20261203-4-3.pdf", "universite")])


class AkisTabani(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.id().split(".")[-1] + "_durum.json")
        self.addCleanup(lambda: self.tmp.unlink(missing_ok=True))

    def _calistir(self, ayar=AYAR, bugun=dt.date(2026, 12, 4), tg_sonuc=True, ep_sonuc=True):
        ilanlar = {
            dt.date(2026, 12, 4): [takip.Ilan("a.pdf", "A Üniversitesi", "http://x/a.pdf", "04.12.2026"),
                                   takip.Ilan("b.pdf", "B Üniversitesi", "http://x/b.pdf", "04.12.2026")],
            dt.date(2026, 12, 3): [takip.Ilan("c.pdf", "C Üniversitesi", "http://x/c.pdf", "03.12.2026")],
        }
        metinler = {"a.pdf": ZIRAAT_ILANI + "\nSon Başvuru Tarihi: 18.12.2026", "b.pdf": BASKA_ALAN, "c.pdf": ""}
        with mock.patch.object(takip, "DURUM_DOSYASI", self.tmp), \
             mock.patch.object(takip.yaml, "safe_load", return_value=ayar), \
             mock.patch.object(takip, "cesitli_ilanlar", side_effect=lambda g, kamu=False: [
                 i for i in ilanlar.get(g, []) if kamu or i.kaynak == "universite"]), \
             mock.patch.object(takip, "ilan_metni", side_effect=lambda i: metinler[i.anahtar]), \
             mock.patch.object(takip, "telegram_gonder", return_value=tg_sonuc) as tg, \
             mock.patch.object(takip, "eposta_gonder", return_value=ep_sonuc) as ep, \
             mock.patch.object(takip, "kanal_var", return_value=True), \
             mock.patch.object(takip.time, "sleep"):
            self.cikis = takip.calistir(bugun=bugun)
        return tg, ep


class AkisTest(AkisTabani):
    def test_uyan_ilan_ve_okunamayan_ozet_bir_kez_bildirilir(self):
        tg, ep = self._calistir()
        self.assertEqual(tg.call_count, 2)
        self.assertIn("A Üniversitesi", tg.call_args_list[0][0][0])
        self.assertIn("http://x/a.pdf", tg.call_args_list[0][0][0])
        self.assertIn("C Üniversitesi", tg.call_args_list[1][0][0])  # okunamayan özeti
        self.assertEqual(ep.call_count, 1)
        self.assertEqual(sorted(json.loads(self.tmp.read_text())["gorulen"]), ["a.pdf", "b.pdf", "c.pdf"])

        self.assertIn("Son başvuru: 18.12.2026", tg.call_args_list[0][0][0])
        self.assertIn("14 gün kaldı", tg.call_args_list[0][0][0])

        tg2, ep2 = self._calistir()
        self.assertEqual((tg2.call_count, ep2.call_count), (0, 0))

        # Son başvurudan 3 gün önce tek bir hatırlatma
        tg3, ep3 = self._calistir(bugun=dt.date(2026, 12, 15))
        self.assertEqual(tg3.call_count, 1)
        self.assertIn("HATIRLATMA", tg3.call_args[0][0])
        self.assertIn("Hatırlatma", ep3.call_args[0][0])
        tg4, _ = self._calistir(bugun=dt.date(2026, 12, 16))
        self.assertEqual(tg4.call_count, 0)
        # Süresi geçince kayıttan silinir
        self._calistir(bugun=dt.date(2026, 12, 19))
        self.assertEqual(json.loads(self.tmp.read_text())["hatirlatmalar"], [])

    def test_kanal_yoksa_kaydetmez(self):
        with mock.patch.object(takip, "DURUM_DOSYASI", self.tmp), \
             mock.patch.object(takip, "kanal_var", return_value=False), \
             mock.patch.object(takip, "cesitli_ilanlar", return_value=[]):
            takip.calistir(bugun=dt.date(2026, 12, 4))
        self.assertFalse(self.tmp.exists())

    def test_okunamayan_bildirimi_kapatilabilir(self):
        tg, _ = self._calistir({**AYAR, "okunamayanlari_bildir": False})
        self.assertEqual(tg.call_count, 1)


KAMU_AYAR = {**AYAR, "kamu_ilanlari": True,
             "kamu_bolumler": ["ziraat mühendis", "ziraat fakülte", "bitki koruma"]}

BELEDIYE_ILANI = """Mucur Belediye Başkanlığından:
İLK DEFA ATANMAK ÜZERE MEMUR ALIM İLANI
Belediye Başkanlığı bünyesinde 657 sayılı Devlet Memurları Kanununa tabi olarak istihdam edilmek üzere
aşağıda unvanı, sınıfı, derecesi, adedi belirtilen boş kadrolara memur alınacaktır.
Sıra Sınıfı Unvanı Derece Adet KPSS Puan Türü Nitelikler
1 TH Mühendis 9 1 KPSSP3 Üniversitelerin Ziraat Mühendisliği bölümünden mezun olmak.
2 GİH Zabıta Memuru 9 2 KPSSP94 Önlisans mezunu olmak.
Başvurular 08.12.2026 - 19.12.2026 tarihleri arasında şahsen yapılacaktır.
Sınav ücreti T.C. Ziraat Bankası hesabına yatırılacaktır.
""" + "Genel şartlar açıklama satırı.\n" * 10

ZABITA_ILANI = BELEDIYE_ILANI.replace("Ziraat Mühendisliği", "İnşaat Mühendisliği")
YONETMELIK = BELEDIYE_ILANI.replace("İLK DEFA ATANMAK ÜZERE MEMUR ALIM İLANI", "YÖNETMELİK DEĞİŞİKLİĞİ").replace(
    "istihdam edilmek üzere", "uygulanmak üzere").replace("memur alınacaktır", "hükümler uygulanır")


class KamuEslestirTest(unittest.TestCase):
    def test_ziraat_muhendisi_kadrosu_bulunur(self):
        s = takip.eslestir_kamu(BELEDIYE_ILANI, KAMU_AYAR)
        self.assertTrue(s.eslesti)
        self.assertEqual(len(s.satirlar), 1)
        self.assertIn("Ziraat Mühendisliği", s.satirlar[0])

    def test_ziraat_bankasi_eslesmez(self):
        self.assertFalse(takip.eslestir_kamu(ZABITA_ILANI, KAMU_AYAR).eslesti)

    def test_alim_ilani_degilse_eslesmez(self):
        self.assertFalse(takip.eslestir_kamu(YONETMELIK, KAMU_AYAR).eslesti)

    def test_fakulte_sarti_bulunur(self):
        metin = ("Rekabet Kurumu Başkanlığından:\nREKABET UZMAN YARDIMCILIĞI GİRİŞ SINAVI İLANI\n"
                 "15 kişilik kadro için iktisat, işletme, hukuk ile ziraat fakültelerinden mezun olmak.\n"
                 + "Açıklama satırı.\n" * 15)
        self.assertTrue(takip.eslestir_kamu(metin, KAMU_AYAR).eslesti)

    def test_son_basvuru_tarihi_okunur(self):
        self.assertEqual(takip.son_basvuru_tarihi(BELEDIYE_ILANI, dt.date(2026, 12, 5)),
                         (dt.date(2026, 12, 19), False))

    def test_uzun_tireli_tarih_araligi(self):
        metin = "Başvuru ve Sınav Takvimi Başvuru Tarihi 24.12.2026 — 14.01.2027 Adaylar"
        self.assertEqual(takip.son_basvuru_tarihi(metin, dt.date(2026, 12, 4)), (dt.date(2027, 1, 14), False))

    def test_kamu_listesi_yoksa_bolumler_kullanilir(self):
        self.assertTrue(takip.eslestir_kamu(BELEDIYE_ILANI.replace("Ziraat Mühendisliği", "Bitki Koruma"),
                                            AYAR).eslesti)


class KamuAkisTest(AkisTabani):
    def _calistir_kamu(self, ayar, bugun=dt.date(2026, 12, 5), tg_sonuc=True):
        ilanlar = [takip.Ilan("u.pdf", "U Üniversitesi", "http://x/u.pdf", "05.12.2026"),
                   takip.Ilan("k.pdf", "Mucur Belediye Başkanlığından", "http://x/k.pdf", "05.12.2026", "kamu"),
                   takip.Ilan("z.pdf", "Gerede Belediye Başkanlığından", "http://x/z.pdf", "05.12.2026", "kamu"),
                   takip.Ilan("r.pdf", "Bir Bakanlıktan", "http://x/r.pdf", "05.12.2026", "kamu")]
        metinler = {"u.pdf": BASKA_ALAN, "k.pdf": BELEDIYE_ILANI, "z.pdf": ZABITA_ILANI, "r.pdf": ""}
        with mock.patch.object(takip, "DURUM_DOSYASI", self.tmp), \
             mock.patch.object(takip.yaml, "safe_load", return_value=ayar), \
             mock.patch.object(takip, "cesitli_ilanlar", side_effect=lambda g, kamu=False: [
                 i for i in ilanlar if g == bugun and (kamu or i.kaynak == "universite")]), \
             mock.patch.object(takip, "ilan_metni", side_effect=lambda i: metinler[i.anahtar]), \
             mock.patch.object(takip, "telegram_gonder", return_value=tg_sonuc) as tg, \
             mock.patch.object(takip, "eposta_gonder", return_value=True) as ep, \
             mock.patch.object(takip, "kanal_var", return_value=True), \
             mock.patch.object(takip.time, "sleep"):
            takip.calistir(bugun=bugun)
        return tg, ep

    def test_kamu_ilani_bildirilir_okunamayan_kamu_ilani_bildirilmez(self):
        tg, ep = self._calistir_kamu(KAMU_AYAR)
        self.assertEqual(tg.call_count, 1)
        mesaj = tg.call_args[0][0]
        self.assertIn("🏛️", mesaj)
        self.assertIn("Mucur", mesaj)
        self.assertIn("kamu personel alımı", mesaj)
        self.assertIn("Son başvuru: 19.12.2026", mesaj)
        self.assertIn("kamu", ep.call_args[0][0])
        durum = json.loads(self.tmp.read_text())
        self.assertEqual(durum["hatirlatmalar"][0]["kaynak"], "kamu")
        self.assertEqual(durum["hafta"]["taranan"], 4)

        tg, _ = self._calistir_kamu(KAMU_AYAR, bugun=dt.date(2026, 12, 16))  # hatırlatma
        self.assertIn("kamu personel alımı", tg.call_args[0][0])

    def test_kapaliysa_kamu_ilanlari_taranmaz(self):
        tg, _ = self._calistir_kamu({**KAMU_AYAR, "kamu_ilanlari": False})
        self.assertEqual(tg.call_count, 0)
        self.assertEqual(json.loads(self.tmp.read_text())["gorulen"], ["u.pdf"])

    def test_sonradan_acilinca_eski_gunler_kamu_icin_taranir(self):
        bugun = dt.date(2026, 12, 5)
        self._calistir_kamu({**KAMU_AYAR, "kamu_ilanlari": False}, bugun=bugun)
        # 5 Aralık artık "eski gün" (geri >= 2) olduğunda kamu taraması açılıyor
        with mock.patch.object(takip, "cesitli_ilanlar", wraps=lambda g, kamu=False: []) as ci, \
             mock.patch.object(takip, "DURUM_DOSYASI", self.tmp), \
             mock.patch.object(takip.yaml, "safe_load", return_value={**KAMU_AYAR, "gun_sayisi": 3}), \
             mock.patch.object(takip, "kanal_var", return_value=True):
            takip.calistir(bugun=bugun + dt.timedelta(days=2))
        self.assertIn(mock.call(bugun, True), ci.call_args_list)


class GonderimHatasiTest(AkisTabani):
    def _gorulen(self):
        return sorted(json.loads(self.tmp.read_text())["gorulen"]) if self.tmp.exists() else []

    def test_hicbir_kanal_ulasmazsa_kaydedilmez_ve_tekrar_denenir(self):
        self._calistir(tg_sonuc=False, ep_sonuc=False)
        self.assertEqual(self.cikis, 1)
        self.assertEqual(self._gorulen(), [])
        tg, _ = self._calistir()  # kanal düzelince aynı ilan yeniden gelir
        self.assertEqual(self.cikis, 0)
        self.assertIn("A Üniversitesi", tg.call_args_list[0][0][0])
        self.assertEqual(self._gorulen(), ["a.pdf", "b.pdf", "c.pdf"])

    def test_bir_kanal_ulasirsa_kaydedilir_ama_uyarilir(self):
        self._calistir(tg_sonuc=False, ep_sonuc=True)
        self.assertEqual(self.cikis, 1)
        self.assertEqual(self._gorulen(), ["a.pdf", "b.pdf", "c.pdf"])

    def test_yalnizca_telegram_ayarliysa(self):
        self._calistir(tg_sonuc=True, ep_sonuc=None)
        self.assertEqual(self.cikis, 0)
        self.tmp.unlink()
        self._calistir(tg_sonuc=False, ep_sonuc=None)
        self.assertEqual((self.cikis, self._gorulen()), (1, []))

    def test_ozet_gitmezse_sonraki_calismada_tekrar_gelir(self):
        self._calistir()
        self._calistir(bugun=dt.date(2026, 12, 6), tg_sonuc=False, ep_sonuc=False)
        tg, _ = self._calistir(bugun=dt.date(2026, 12, 6))
        self.assertIn("HAFTALIK ÖZET", tg.call_args[0][0])


class TelegramTest(unittest.TestCase):
    def setUp(self):
        ortam = mock.patch.dict(takip.os.environ, {"TELEGRAM_BOT_TOKEN": "t", "TELEGRAM_CHAT_ID": "1"})
        ortam.start()
        self.addCleanup(ortam.stop)
        uyku = mock.patch.object(takip.time, "sleep")
        uyku.start()
        self.addCleanup(uyku.stop)

    @staticmethod
    def _yanit(kod, govde=None):
        r = mock.Mock(status_code=kod, ok=kod == 200, text=json.dumps(govde or {}))
        r.json.return_value = govde or {}
        return r

    def test_html_reddedilirse_duz_metin_gider(self):
        with mock.patch.object(takip.requests, "post",
                               side_effect=[self._yanit(400), self._yanit(200)]) as post:
            self.assertTrue(takip.telegram_gonder("<b>A &amp; B</b>"))
        self.assertEqual(post.call_args[1]["data"]["text"], "A & B")
        self.assertNotIn("parse_mode", post.call_args[1]["data"])

    def test_cok_uzun_mesaj_duz_metin_kesilerek_gider(self):
        with mock.patch.object(takip.requests, "post", return_value=self._yanit(200)) as post:
            self.assertTrue(takip.telegram_gonder('<a href="u">x</a>' * 1000))
        self.assertEqual(post.call_count, 1)
        self.assertLessEqual(len(post.call_args[1]["data"]["text"]), 4000)

    def test_cok_sik_gonderimde_bekleyip_tekrar_dener(self):
        with mock.patch.object(takip.requests, "post", side_effect=[
                self._yanit(429, {"parameters": {"retry_after": 3}}), self._yanit(200)]):
            self.assertTrue(takip.telegram_gonder("merhaba"))

    def test_ag_hatasi_false_doner(self):
        with mock.patch.object(takip.requests, "post", side_effect=takip.requests.ConnectionError()):
            self.assertFalse(takip.telegram_gonder("merhaba"))

    def test_ayarlanmamissa_none(self):
        with mock.patch.dict(takip.os.environ, {"TELEGRAM_BOT_TOKEN": ""}):
            self.assertIsNone(takip.telegram_gonder("merhaba"))


class HaftalikOzetTest(AkisTabani):
    # 04.12.2026 cuma, 06.12.2026 pazar
    def test_ozet_gununde_bir_kez_gelir(self):
        tg, ep = self._calistir()  # cuma: özet yok
        self.assertNotIn("HAFTALIK", " ".join(c[0][0] for c in tg.call_args_list))

        tg, ep = self._calistir(bugun=dt.date(2026, 12, 6))  # pazar
        self.assertEqual(tg.call_count, 1)
        ozet = tg.call_args[0][0]
        self.assertIn("HAFTALIK ÖZET", ozet)
        self.assertIn("Taranan yeni ilan: 3", ozet)
        self.assertIn("bölümlerinize uyan: 1", ozet)
        self.assertIn("okunamayan: 1", ozet)
        self.assertIn("Bu hafta bulunan ilanlar", ozet)
        self.assertIn("A Üniversitesi", ozet)
        self.assertIn("18.12 — ", ozet)  # başvurusu açık olanlar
        self.assertIn("12 gün kaldı", ozet)
        self.assertEqual(ep.call_args[0][0], "Haftalık özet: Arş. Gör. ilanları")

        tg, _ = self._calistir(bugun=dt.date(2026, 12, 6))  # aynı gün ikinci çalışma
        self.assertEqual(tg.call_count, 0)

        tg, _ = self._calistir(bugun=dt.date(2026, 12, 13))  # sonraki pazar
        ozet = tg.call_args[0][0]
        self.assertIn("Taranan yeni ilan: 0", ozet)
        self.assertIn("yeni ilan çıkmadı", ozet)
        self.assertIn("A Üniversitesi", ozet)  # hâlâ başvurusu açık

        tg, _ = self._calistir(bugun=dt.date(2026, 12, 20))  # son tarih geçti
        self.assertNotIn("A Üniversitesi", tg.call_args[0][0])

    def test_kapatilabilir(self):
        self._calistir()
        tg, _ = self._calistir({**AYAR, "haftalik_ozet_gunu": "kapalı"}, bugun=dt.date(2026, 12, 6))
        self.assertEqual(tg.call_count, 0)

    def test_gun_ayari(self):
        self.assertEqual(takip.ozet_gunu({"haftalik_ozet_gunu": "Çarşamba"}), 2)
        self.assertEqual(takip.ozet_gunu({}), 6)
        self.assertIsNone(takip.ozet_gunu({"haftalik_ozet_gunu": False}))

    def test_uzun_ozet_telegram_sinirini_asmaz(self):
        url = takip.RG + "/2026/12/20261204-4-10.pdf"
        bulunanlar = [{"anahtar": f"{i}.pdf", "kurum": f"Uzun Adlı Bir Teknik Üniversitesi {i} Rektörlüğünden",
                       "url": url, "tarih": "04.12.2026", "bulundu": "2026-12-04", "tur": "ilan",
                       "son": "2026-12-18" if i % 2 else None} for i in range(60)]
        ozet = takip.haftalik_ozet_mesaji({"bulunanlar": bulunanlar}, dt.date(2026, 12, 6))
        self.assertLessEqual(len(ozet), 4000)
        self.assertIn("ilan daha", ozet)

    def test_kacirilan_gun_telafi_edilir(self):
        durum = {"son_ozet": "2026-11-29"}
        self.assertTrue(takip.ozet_zamani_mi({}, durum, dt.date(2026, 12, 7)))  # pazartesi
        self.assertFalse(takip.ozet_zamani_mi({}, durum, dt.date(2026, 12, 4)))


if __name__ == "__main__":
    unittest.main()
