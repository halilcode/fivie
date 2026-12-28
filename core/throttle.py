"""Basit istek sınırları (giriş denemesi, kayıt, TMDB'den içe aktarma…). Sayaçlar önbellekte tutulur."""
from django.conf import settings
from django.core.cache import cache


def client_ip(request):
    """İsteği yapanın IP adresi. ngrok gibi bir tünelin arkasındaysa gerçek adres X-Forwarded-For'dadır;
    istemci bu başlığa kendi değerini ekleyebileceği için tünelin eklediği son değer alınır."""
    if getattr(settings, "BEHIND_PROXY", False):
        forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
        if forwarded:
            return forwarded.split(",")[-1].strip()
    return request.META.get("REMOTE_ADDR", "")


def _key(name):
    return "sinir:" + name


def count(name):
    return cache.get(_key(name)) or 0


def blocked(name, limit):
    """Sınıra ulaşıldı mı? (sayacı artırmaz)"""
    return count(name) >= limit


def hit(name, window):
    """Sayacı bir artırır; sayaç ilk artıştan `window` saniye sonra sıfırlanır. Yeni değeri döndürür."""
    key = _key(name)
    cache.add(key, 0, window)
    try:
        return cache.incr(key)
    except ValueError:  # tam bu arada süresi dolduysa
        cache.set(key, 1, window)
        return 1


def over(name, limit, window):
    """Bir kullanım say; sınır aşıldıysa True."""
    return hit(name, window) > limit
