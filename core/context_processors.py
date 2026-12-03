"""Tüm şablonlarda kullanılan site geneli değerler."""

# TMDB'nin onaylı logoları (https://www.themoviedb.org/about/logos-attribution).
# Koşullar gereği logo değiştirilmeden (renk, oran, döndürme) ve fivie logosundan daha az belirgin kullanılır.
TMDB_LOGO_SHORT = ("https://www.themoviedb.org/assets/v4/logos/v2/"
                   "blue_short-8e7b30f73a4020692ccca9c88bafe5dcb6f8a62a4c6bc55cd9ba82bb2cd95f6c.svg")
TMDB_LOGO_SQUARE = ("https://www.themoviedb.org/assets/v4/logos/v2/"
                    "blue_square_2-d537fb228cf3ded904ef09b136fe3fec72548ebc1fea3fbbd1ad9e36364db38b.svg")


def site(request):
    return {"tmdb_logo_short": TMDB_LOGO_SHORT, "tmdb_logo_square": TMDB_LOGO_SQUARE}
