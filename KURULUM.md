# Araştırma Görevlisi İlan Takip Sistemi — Kurulum

Sistem günde 3 kez (09:17, 14:17, 19:17) **Resmî Gazete**'nin "Çeşitli İlânlar" bölümündeki
üniversite ilanlarını tarar. Sistem her ilanın PDF metnini açar
ve **Araştırma Görevlisi** kadrosunun satırında sizin seçtiğiniz bölümlerden biri geçiyorsa
size **Telegram** ve **e-posta** ile bildirim gönderir. Aynı ilan için ikinci kez bildirim gelmez.

Ayrıca aynı bölümdeki **kamu kurumu personel alım ilanlarını** (bakanlık, belediye, kalkınma ajansı,
uzman yardımcılığı sınavları vb.) tarar; ziraat mühendisi alımı ya da ziraat fakültesi mezunu şartı
olanları 🏛️ işaretiyle bildirir.

Toplam kurulum süresi yaklaşık 15 dakikadır. Ücretsizdir.

---

## 1. Telegram botu oluşturun (5 dk)

1. Telegram'da **@BotFather**'ı açın ve `/newbot` yazın.
2. Bota bir ad verin (örn. `Arş Gör İlan`) ve sonu `bot` ile biten bir kullanıcı adı verin
   (örn. `arsgor_ilan_benim_bot`).
3. BotFather size bir **token** verir (`123456789:AA...` biçiminde). Bunu kaydedin: **TELEGRAM_BOT_TOKEN**.
4. Yeni botunuzu açın ve **Start** düğmesine basın (bir mesaj da yazabilirsiniz).
5. Tarayıcıda şu adresi açın (TOKEN yerine kendi token'ınızı yazın):
   `https://api.telegram.org/botTOKEN/getUpdates`
   Sayfada `"chat":{"id":123456789` kısmındaki sayı sizin **TELEGRAM_CHAT_ID** değerinizdir.

## 2. Gmail uygulama şifresi alın (3 dk)

1. Google hesabınızda **2 Adımlı Doğrulama** açık olmalıdır.
2. <https://myaccount.google.com/apppasswords> adresine gidin, bir ad yazın (örn. `ilan takip`)
   ve **Oluştur**'a basın.
3. Size verilen 16 haneli şifreyi boşluksuz kaydedin: **EMAIL_UYGULAMA_SIFRESI**.
   (Bu, normal Gmail şifreniz değildir. Yalnızca bu sistem kullanır ve istediğiniz zaman silebilirsiniz.)

## 3. GitHub'a yükleyin (5 dk)

1. <https://github.com> adresinde ücretsiz bir hesap açın.
2. Sağ üstte **+ → New repository** seçin. Ad olarak `arsgor-ilan-takip` yazın,
   **Private** seçin ve **Create repository**'ye basın.
3. **uploading an existing file** bağlantısına tıklayın. Zip'ten çıkan dosyaları
   (`takip.py`, `ayarlar.yaml`, `requirements.txt`, `KURULUM.md`, `tests` klasörü) sürükleyip bırakın,
   ardından **Commit changes**'e basın.
4. Gizli `.github` klasörü sürükle-bırak ile yüklenmeyebilir. Bu yüzden şu adımı elle yapın:
   **Add file → Create new file** seçin, dosya adına `.github/workflows/takip.yml` yazın.
   İçine zip'teki `.github/workflows/takip.yml` dosyasının içeriğini yapıştırın ve **Commit changes**'e basın.

## 4. Şifreleri GitHub'a girin (2 dk)

Depoda **Settings → Secrets and variables → Actions → New repository secret** yolunu izleyin
ve şunları tek tek ekleyin:

| Ad | Değer |
|---|---|
| `TELEGRAM_BOT_TOKEN` | 1. adımdaki token |
| `TELEGRAM_CHAT_ID` | 1. adımdaki sayı |
| `EMAIL_ADRES` | Gmail adresiniz |
| `EMAIL_UYGULAMA_SIFRESI` | 2. adımdaki 16 haneli şifre |
| `EMAIL_ALICI` | *(isteğe bağlı)* Bildirimler başka bir adrese gidecekse o adres; virgülle birden fazla adres yazabilirsiniz |

Bu bilgiler GitHub'da şifreli saklanır. Dosyalara yazılmaz ve başkaları göremez.

## 5. Deneyin

1. Depoda **Actions** sekmesine gidin ve **Arş. Gör. ilan takibi**'ni seçin.
2. **Run workflow**a basın, **mod** olarak `test_bildirimi` seçin ve çalıştırın.
   Telegram'a ve e-postanıza test mesajı gelmelidir.
3. Aynısını **mod** `normal` seçerek bir kez daha çalıştırın. Bu, ilk taramayı yapar ve şu anda açık olan,
   filtrenize uyan ilanları (en fazla 20 tane) gönderir.

Bundan sonra sistem kendi kendine çalışır.

---

## Bölümleri değiştirmek

GitHub'da `ayarlar.yaml` dosyasını açın ve kalem simgesine basın. `bolumler:` listesine ekleme
yapabilir ya da istemediğiniz bölümlerin başına `#` koyabilirsiniz. Ardından **Commit changes**'e basın.
Büyük/küçük harf ve Türkçe karakter farkı önemsizdir (`TARLA BİTKİLERİ` = `tarla bitkileri`).

## Bilinmesi gerekenler

- **Resim olarak yüklenen ilanlar:** Bazı üniversiteler ilan PDF'ini taranmış resim olarak yükler. Sistem bunları
  metin tanıma (OCR) ile okur. Yine de okunamayan olursa linkleri tek bir ⚠️ mesajında gelir
  (kapatmak için `okunamayanlari_bildir: false`).
- **Son başvuru tarihi ve hatırlatma:** Her bildirimde son başvuru tarihi ve kalan gün yazar. Tarih ilanda
  açıkça yoksa "yayım tarihinden itibaren 15 gün" gibi ifadelerden hesaplanır (bu durumda mesajda belirtilir).
  Son başvurudan 3 gün önce ayrıca hatırlatma e-postası gelir (`hatirlatma_gun` ile değiştirilebilir, 0 = kapalı).
- **Haftalık özet:** Her pazar sabahı Telegram'a ve e-postanıza 📊 bir özet gelir: hafta boyunca kaç ilan
  tarandığı, bölümlerinize uyan ilanlar, başvurusu hâlâ açık olanlar (son tarihe göre sıralı) ve son başvuru
  tarihi okunamayanlar. O hafta hiç ilan çıkmasa da özet gelir; böylece sistemin çalıştığını anlarsınız.
  Günü `haftalik_ozet_gunu` ile değiştirebilirsiniz (`kapali` = gönderilmez). Özeti hemen görmek için
  **Actions → Run workflow** ile **mod** `haftalik_ozet` seçin.
- **İptal / düzeltme ilanları:** Takip ettiğiniz bölümlerle ilgili iptal veya düzeltme ilanları ❌ / ✏️ ile bildirilir.
- **Kamu kurumu alımları:** `ayarlar.yaml` içindeki `kamu_bolumler` listesindeki ifadelerden biri,
  personel alım ya da giriş sınavı ilanında geçerse 🏛️ ile bildirilir (kapatmak için `kamu_ilanlari: false`).
  Kurumların Resmî Gazete'ye vermeyip yalnızca **Kariyer Kapısı**'nda (kariyerkapisi.gov.tr/isealim)
  yayımladığı ilanlar bu sistemde görünmez (Kariyer Kapısı'na GitHub sunucularından erişilemediği
  bildiriliyor). Bunlara ara sıra kariyerkapisi.gov.tr/isealim adresinden bakmanız iyi olur.
  KPSS ile yapılan merkezi yerleştirmeler (ÖSYM tercih kılavuzları) de kapsam dışıdır. Metni okunamayan kamu
  ilanları, çoğu ilgisiz olduğu için ayrıca bildirilmez.
- **Kapsam:** Resmî Gazete'de yayımlanmayıp yalnızca üniversitenin kendi sitesinde veya ilan.gov.tr'de
  yayımlanan ilanlar kaçabilir. (ilan.gov.tr otomatik erişime izin vermiyor.)
- **Hata olursa:** Resmî Gazete'ye ulaşılamazsa çalışma kırmızı ✗ ile biter ve GitHub size otomatik e-posta atar.
- **Bildirim gönderilemezse:** Bir bildirim ne Telegram'dan ne e-postadan gidebildiyse ilanlar "görüldü" sayılmaz;
  bir sonraki çalışmada yeniden gönderilir (bazı mesajlar iki kez gelebilir ama ilan kaçmaz). Kanallardan yalnızca
  biri bozuksa bildirimler diğerinden gelir. Her iki durumda da çalışma ✗ ile biter ve GitHub size e-posta atar.
  Sorunu bulmak için **mod** `test_bildirimi` ile çalıştırın; hangi kanalın gönderemediği yazar.
- **60 gün kuralı:** GitHub, 60 gün boyunca hiç değişiklik olmayan depolarda zamanlanmış çalışmaları
  durdurur. Sistem yeni ilan gördükçe ve her haftalık özette kayıt dosyasını güncellediği için bu genelde sorun olmaz.
  Durursa **Actions** sekmesindeki **Enable workflow** düğmesine basmanız yeterlidir.
- **Son başvuru tarihleri:** Bildirim yalnızca bir uyarıdır. Kesin şartlar ve tarihler için her zaman
  ilanın aslına ve Resmî Gazete'ye bakın.

## Kendi bilgisayarınızda denemek (isteğe bağlı)

```bash
pip install -r requirements.txt
python takip.py --deneme        # bildirim göndermeden bulduklarını listeler
python -m unittest discover -s tests
```
