"""Tüm şablonlarda kullanılan site geneli değerler."""
from django.core.cache import cache

# TMDB'nin onaylı logoları (https://www.themoviedb.org/about/logos-attribution).
# Koşullar gereği logo değiştirilmeden (renk, oran, döndürme) ve fivie logosundan daha az belirgin kullanılır.
TMDB_LOGO_SHORT = ("https://www.themoviedb.org/assets/v4/logos/v2/"
                   "blue_short-8e7b30f73a4020692ccca9c88bafe5dcb6f8a62a4c6bc55cd9ba82bb2cd95f6c.svg")
TMDB_LOGO_SQUARE = ("https://www.themoviedb.org/assets/v4/logos/v2/"
                    "blue_square_2-d537fb228cf3ded904ef09b136fe3fec72548ebc1fea3fbbd1ad9e36364db38b.svg")

SITE_DESCRIPTION = "Film ve dizileri puanla, düşüncelerini yaz, listeler oluştur. Türkiye'nin film ve dizi topluluğu."


def share_image(url):
    """Paylaşım önizlemesi için yatay, hafif görsel: TMDB arka planlarının w780 boyu (WhatsApp büyük görselleri sevmez)."""
    return url.replace("/w1280/", "/w780/").replace("/original/", "/w780/") if url else ""


def default_share_image():
    """Sayfanın kendi görseli yoksa: şu an en popüler yapımın arka planı."""
    url = cache.get("og:default")
    if url is None:
        from .models import Title
        t = Title.objects.exclude(backdrop_url="").order_by("-popularity").only("backdrop_url").first()
        url = share_image(t.backdrop_url) if t else ""
        cache.set("og:default", url, 60 * 60)
    return url


def site(request):
    return {
        "tmdb_logo_short": TMDB_LOGO_SHORT,
        "tmdb_logo_square": TMDB_LOGO_SQUARE,
        "site_description": SITE_DESCRIPTION,
        "og_default_image": default_share_image(),
        "og_url": request.build_absolute_uri(request.path),
    }
