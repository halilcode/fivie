# 🎬 Perde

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

- TMDB entegrasyonu ile gerçek afişler ve geniş katalog (Türkçe meta veri)
- Bildirimler (beğeni, yorum, takip)
- Dizilerde sezon ve bölüm bazında takip
- Tailwind'i CDN yerine derlenmiş CSS ile sunmak, PostgreSQL ve canlıya alma
