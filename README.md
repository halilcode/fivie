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

Django 6 · SQLite (geliştirme) · Tailwind CSS · HTMX · Alpine.js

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
