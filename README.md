# fivie

Türkçe film ve dizi puanlama topluluğu. Letterboxd / IMDb tarzı ama yerel.

## Özellikler

- **5 yıldızlı puanlama** (yarım yıldız destekli: ½ … ★★★★★)
- **İzledim / Favori / İzleme listesi**: tek tıkla, sayfa yenilenmeden
- **Günlük (izleme geçmişi)**: her izleme tarihli bir kayıt, tekrar izleme işareti
- **İncelemeler**: düşüncelerini yaz, **spoiler uyarısı** ekle (başkalarına bulanık görünür)
- **Beğeni ve yorum**: incelemeleri beğen, altına yorum yaz
- **Listeler**: "En İyi 10 Bilim Kurgu" gibi sıralı ya da "Favorilerimmmss" gibi serbest listeler; film ve dizi karışık olabilir
- **Takip**: takip ettiklerinin ne izlediğini ana sayfada ve yapım sayfasında gör
- **Profil**: favoriler, puan dağılımı, günlük, izlenenler, izleme listesi, listeler
- **Türkçe arama**: "ŞAHSİYET", "sahsiyet", "Şahsiyet" hepsi bulur; oyuncu ve yönetmene göre de arar
- **Yönetim paneli**: `/yonetim/` adresinden film, dizi ve tür ekleme

## Teknoloji

Django 6 · PostgreSQL 17 (.env'de POSTGRES_* yoksa SQLite) · Tailwind CSS · HTMX · Alpine.js

## Kurulum

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python manage.py migrate
.venv\Scripts\python manage.py seed          # örnek yapımlar, kullanıcılar, incelemeler, listeler
.venv\Scripts\python manage.py createsuperuser  # yönetim paneli için
.venv\Scripts\python manage.py runserver
```

Ardından http://localhost:8000 adresini aç.

Örnek kullanıcılar (selin, mert, zeynep, kaan, deniz) yalnızca içerik içindir, onlarla giriş yapılamaz. Kendi hesabını `/kayit/` sayfasından aç.

## TMDB: gerçek afişler ve geniş katalog

1. https://www.themoviedb.org adresinde ücretsiz hesap aç → **Ayarlar → API** sayfasından anahtar al.
2. Proje kökündeki `.env` dosyasına ekle (örnek: `.env.example`):
   ```
   TMDB_API_KEY=buraya_anahtar
   ```
   v3 "API Key" de, v4 "API Read Access Token" da çalışır.
3. Toplu içe aktar:
   ```powershell
   .venv\Scripts\python manage.py tmdb_import --all                # önerilen: popüler -> yıl yıl derin tarama -> ayrıntılar
   .venv\Scripts\python manage.py tmdb_import                      # yalnızca popüler / en iyi / trend / vizyondakiler (TMDB sınırı: liste başına 10.000)
   .venv\Scripts\python manage.py tmdb_import --by-year --min-votes 5  # daha da geniş katalog
   .venv\Scripts\python manage.py tmdb_import --details            # ayrıntısı eksikleri tamamla (popülerden başlar)
   .venv\Scripts\python manage.py tmdb_import --title "Kış Uykusu"  # tek yapım
   ```
   Komut tekrar çalıştırılabilir: var olanları günceller, eksikleri ekler.

Nasıl çalışır:
- Toplu içe aktarma liste verisini (ad, yıl, özet, afiş, tür, popülerlik) hızlıca çeker. Yönetmen, oyuncular, süre, sezon gibi ayrıntılar `--details` ile hemen, yoksa yapım sayfası ilk açıldığında otomatik tamamlanır.
- **Arama TMDB'ye bağlıdır:** sitede olmayan herhangi bir film/dizi aranınca "TMDB'den ekle" altında çıkar; tıklanınca bilgileri ve afişiyle eklenir. Listelere de doğrudan TMDB'den yapım eklenebilir. Böylece tüm TMDB kataloğu erişilebilir.
- Elle/seed ile eklenmiş yapımlar ad + yıl ile TMDB kaydıyla eşleştirilir, kopya oluşmaz.
- Türkçe veri (`tr-TR`) önceliklidir; Türkçe özet yoksa İngilizcesi kullanılır.
- TMDB kullanım koşulları gereği her sayfanın altında ve `/hakkinda/` sayfasında TMDB'nin onaylı logosu ve resmî atıf metni gösterilir.

### TMDB koşulları (önemli)

- **Ücretsiz kullanım yalnızca ticari olmayan siteler içindir.** Reklam, ücretli üyelik gibi gelir modelleri ticari sayılır; bunlardan önce TMDB ile ticari lisans anlaşması yapılmalı (sales@themoviedb.org).
- **TMDB verisi en fazla 6 ay saklanabilir.** Şu komutu düzenli (ör. haftada bir, zamanlanmış görevle) çalıştırın:
  ```powershell
  .venv\Scripts\python manage.py tmdb_import --refresh
  ```
  `TMDB_REFRESH_DAYS` (varsayılan 150) günden eski kayıtları yeniden çeker; TMDB'den silinmiş ve sitede kullanılmayan yapımları kaldırır, kullanılanları raporlar. Verisi eskimiş bir yapımın sayfası açıldığında da otomatik tazelenir.
- TMDB lisansı sona ererse tüm TMDB verisi silinmelidir.

## Yayına almadan önce

1. Örnek kullanıcıları ve içeriklerini sil (önce neyin silineceğini gösterir):
   ```powershell
   .venv\Scripts\python manage.py demo_sil
   .venv\Scripts\python manage.py demo_sil --onay
   ```
2. `.env` dosyasına `CONTACT_EMAIL=` ekle: Hakkında sayfasında telif ve içerik kaldırma talepleri için gösterilir.
3. Kullanım koşulları ve KVKK aydınlatma metni / çerez bilgilendirmesi ekle (bir hukukçuya kontrol ettir).
4. `tmdb_import --refresh` için zamanlanmış görev kur.

## Testler

```powershell
.venv\Scripts\python manage.py test core
```

## Proje yapısı

```
config/            Django ayarları ve kök URL'ler
core/models.py     Title, Genre, TitleState (puan + izledim), Review (günlük/inceleme),
                   WatchlistItem, Favorite, ReviewLike, Comment, UserList, ListItem, ListLike, Follow
core/views.py      Sayfalar ve HTMX uç noktaları
core/templates/    Sayfalar ve parçalar (partials/)
core/management/commands/seed.py   Örnek veri
```

## Sıradaki adımlar

- Zamanlanmış görevle TMDB verisini düzenli güncelleme (popülerlik, yeni çıkanlar)
- Bildirimler (beğeni, yorum, takip)
- Dizilerde sezon ve bölüm bazında takip
- Tailwind'i CDN yerine derlenmiş CSS ile sunmak, PostgreSQL ve canlıya alma

## Şifremi unuttum ve Google ile giriş

**E-posta (şifre sıfırlama):** `.env`'de `EMAIL_HOST` yoksa e-posta gönderilmez; her e-posta proje klasöründeki
`gonderilen-epostalar/` klasörüne dosya olarak yazılır. Gerçekten göndermek için `.env`'e ekle:

```
EMAIL_HOST=smtp.gmail.com
EMAIL_PORT=587
EMAIL_HOST_USER=adresin@gmail.com
EMAIL_HOST_PASSWORD=uygulama-sifresi    # Gmail'de normal şifre değil, "Uygulama şifresi"
DEFAULT_FROM_EMAIL=fivie <adresin@gmail.com>
```

**Google ile giriş:** Google Cloud Console → APIs & Services → Credentials → "OAuth client ID" (Web application).
"Authorized redirect URIs" kısmına sitenin adresiyle `/giris/google/geri/` ekle, ör. `http://localhost:8000/giris/google/geri/`.
Verilen bilgileri `.env`'e yaz:

```
GOOGLE_CLIENT_ID=...apps.googleusercontent.com
GOOGLE_CLIENT_SECRET=...
```

## Sunucu (canlı site)

fivie **https://fivie.acusmashorpass.com** adresinde (eski adres http://45.143.11.107:8085 buraya yönlendirir), arkadaşın sunucusunda çalışır (aynı sunucudaki acusmashorpass sitesinden ayrı).

- Kod: `/opt/fivie` · ayarlar ve şifreler: `/opt/fivie/.env` (yalnız sunucuda)
- Docker container'ları: `fivie-web` (site, en fazla 512 MB), `fivie-db` (PostgreSQL 17, en fazla 384 MB, veriler `fivie_pg` biriminde)
- nginx: yalnız `/etc/nginx/sites-available/fivie` (8085 portu, yeni adrese yönlendirme) ve `fivie-alan` (fivie.acusmashorpass.com, 80/443); arkadaşın nginx ayarlarına dokunulmaz
- HTTPS: Let's Encrypt sertifikası (`certbot certonly --webroot -w /var/www/fivie-acme`), kendiliğinden yenilenir. DNS: Cloudflare'de `fivie` A kaydı → 45.143.11.107, gri bulut (yalnız DNS)
- **Güncellemek için:** proje klasöründe PowerShell'de `.\deploy.ps1`. Önce veritabanını `/opt/fivie/yedek/` klasörüne yedekler (son 7 yedek kalır), sonra yeni kodu kurup siteyi yeniden başlatır.
- **Profil fotoğrafları:** sunucuda `/opt/fivie/media/avatars/` klasöründe durur (container'a `/app/media` olarak bağlı). nginx bunları `/media/avatars/` adresinden doğrudan sunar. Her güncellemede bu klasör de `yedek/media-*.tgz` olarak yedeklenir.
- **E-posta ayarı:** proje klasöründe `.\eposta-ayarla.ps1`. Gmail adresini ve uygulama şifresini (myaccount.google.com/apppasswords, 2 Adımlı Doğrulama açık olmalı) sorar, önce deneme e-postası gönderir; giderse sunucudaki `.env`'e yazıp siteyi yeniden başlatır, gitmezse hiçbir şeyi değiştirmez.
- **Google ile giriş ayarı:** `powershell -ExecutionPolicy Bypass -File .\google-ayarla.ps1`. Google Cloud'daki istemci kimliğini ve gizli anahtarı sorar, önce Google'a sorarak dener; doğruysa sunucudaki `.env`'e yazıp siteyi yeniden başlatır. Google Cloud'da yönlendirme adresi: `https://fivie.acusmashorpass.com/giris/google/geri/`
- Kayıtlar: `ssh root@45.143.11.107 "docker logs --tail 100 fivie-web"`
