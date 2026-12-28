"""TMDB (themoviedb.org) entegrasyonu: film/dizi verisi ve afişler.

Bu ürün TMDB API'sini kullanır ancak TMDB tarafından onaylanmış veya sertifikalandırılmış değildir.
"""

import hashlib
import json
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, timedelta
import logging
import time
import urllib.error
import urllib.parse
import urllib.request

from django.conf import settings
from django.core.cache import cache
from django.utils import timezone

from .models import Credit, Genre, Person, Title, tr_normalize

log = logging.getLogger(__name__)

API = "https://api.themoviedb.org/3"
IMG = "https://image.tmdb.org/t/p/"

# TMDB tür kimlikleri -> sitedeki Türkçe tür adları. Dizilerdeki birleşik türler ikiye bölünür.
GENRES = {
    28: ["Aksiyon"], 12: ["Macera"], 16: ["Animasyon"], 35: ["Komedi"], 80: ["Suç"],
    99: ["Belgesel"], 18: ["Dram"], 10751: ["Aile"], 14: ["Fantastik"], 36: ["Tarih"],
    27: ["Korku"], 10402: ["Müzik"], 9648: ["Gizem"], 10749: ["Romantik"], 878: ["Bilim Kurgu"],
    10770: ["TV Filmi"], 53: ["Gerilim"], 10752: ["Savaş"], 37: ["Western"],
    10759: ["Aksiyon", "Macera"], 10762: ["Çocuk"], 10763: ["Haber"], 10764: ["Reality"],
    10765: ["Bilim Kurgu", "Fantastik"], 10766: ["Pembe Dizi"], 10767: ["Talk Show"],
    10768: ["Savaş", "Politik"],
}

COUNTRIES = {
    "TR": "Türkiye", "US": "ABD", "GB": "Birleşik Krallık", "FR": "Fransa", "DE": "Almanya",
    "IT": "İtalya", "ES": "İspanya", "JP": "Japonya", "KR": "Güney Kore", "IN": "Hindistan",
    "CN": "Çin", "CA": "Kanada", "AU": "Avustralya", "MX": "Meksika", "BR": "Brezilya",
    "SE": "İsveç", "DK": "Danimarka", "NO": "Norveç", "RU": "Rusya", "IE": "İrlanda",
    "NZ": "Yeni Zelanda", "BE": "Belçika", "NL": "Hollanda", "PL": "Polonya", "AR": "Arjantin",
    "HK": "Hong Kong", "TW": "Tayvan", "IR": "İran", "CO": "Kolombiya", "FI": "Finlandiya",
    "AT": "Avusturya", "CH": "İsviçre", "IL": "İsrail", "GR": "Yunanistan", "PT": "Portekiz",
    "CZ": "Çekya", "HU": "Macaristan", "TH": "Tayland", "ZA": "Güney Afrika", "EG": "Mısır",
}

PATH = {Title.FILM: "movie", Title.SERIES: "tv"}
KIND = {"movie": Title.FILM, "tv": Title.SERIES}


class TMDBError(Exception):
    pass


class TMDBNotFound(TMDBError):
    pass


def enabled():
    return bool(settings.TMDB_API_KEY)


# ---------------------------------------------------------------- HTTP

def get(path, **params):
    key = settings.TMDB_API_KEY
    if not key:
        raise TMDBError("TMDB_API_KEY tanımlı değil (.env dosyasına ekleyin).")
    params.setdefault("language", settings.TMDB_LANGUAGE)
    headers = {"Accept": "application/json", "User-Agent": "fivie/0.1"}
    if key.startswith("eyJ"):  # v4 okuma token'ı
        headers["Authorization"] = f"Bearer {key}"
    else:  # v3 API anahtarı
        params["api_key"] = key
    url = f"{API}{path}?{urllib.parse.urlencode(params)}"

    for attempt in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=10) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < 3:
                time.sleep(float(e.headers.get("Retry-After") or 1 + attempt))
                continue
            if e.code == 404:
                raise TMDBNotFound(path) from None
            if e.code == 401:
                raise TMDBError("TMDB anahtarı geçersiz (401).") from None
            raise TMDBError(f"TMDB {e.code} hatası: {path}") from None  # URL'yi (anahtarı) loglama
        except (urllib.error.URLError, TimeoutError) as e:
            if attempt == 3:
                raise TMDBError(f"TMDB'ye ulaşılamadı: {e}") from None
            time.sleep(1 + attempt)


# ---------------------------------------------------------------- dönüştürme

def _year(date):
    return int(date[:4]) if date and date[:4].isdigit() else None


def _img(path, size):
    return f"{IMG}{size}{path}" if path else ""


_INVISIBLE = dict.fromkeys(map(ord, "‎‏‪‫‬‭‮⁦⁧⁨⁩﻿"))


def clean(text):
    """TMDB bazen adlara görünmez yön karakterleri ekliyor; temizle."""
    return (text or "").translate(_INVISIBLE).strip()


ANIMATION = 16


def is_anime(genre_ids, language, countries):
    """Anime: Animasyon türünde ve Japonca ya da Japonya yapımı."""
    return ANIMATION in genre_ids and (language == "ja" or "JP" in (countries or []))


def parse(kind, d):
    """Liste, arama ya da detay yanıtını Title alanlarına çevirir. Yalnızca yanıtta olan alanları döndürür."""
    name = clean(d.get("title") or d.get("name"))
    original = clean(d.get("original_title") or d.get("original_name"))
    data = {
        "name": name[:200],
        "original_name": original[:200] if original != name else "",
        "year": _year(d.get("release_date") or d.get("first_air_date")),
        "overview": d.get("overview") or "",
        "poster_url": _img(d.get("poster_path"), "w500"),
        "backdrop_url": _img(d.get("backdrop_path"), "w1280"),
        "popularity": d.get("popularity") or 0,
        "vote_count": d.get("vote_count"),  # yoksa None: upsert dolu değeri silmez
        "genre_ids": d.get("genre_ids") or [g["id"] for g in d.get("genres", [])],
    }
    if "tagline" in d:
        data["tagline"] = (d.get("tagline") or "")[:255]

    codes = d.get("origin_country") or [c["iso_3166_1"] for c in d.get("production_countries", [])]
    if codes:
        data["country"] = ", ".join(COUNTRIES.get(c, c) for c in codes[:3])[:100]
    if data["genre_ids"] and ("original_language" in d or codes):
        data["is_anime"] = is_anime(data["genre_ids"], d.get("original_language"), codes)

    if "credits" in d:  # detay yanıtı
        crew = d["credits"].get("crew", [])
        cast = d["credits"].get("cast", [])[:6]
        data["cast"] = ", ".join(c["name"] for c in cast)[:500]
        if kind == Title.FILM:
            makers, maker_role = [c for c in crew if c.get("job") == "Director"], Credit.DIRECTOR
        else:
            makers, maker_role = d.get("created_by", []), Credit.CREATOR
        # Kişileri TMDB kimliğiyle sakla: aynı adlı farklı kişiler (ör. iki ayrı Tom Holland) karışmasın
        data["_credits"] = [(c["id"], c["name"], maker_role, i) for i, c in enumerate(makers) if c.get("id")] + [
            (c["id"], c["name"], Credit.CAST, i) for i, c in enumerate(cast) if c.get("id")]
        if kind == Title.FILM:
            data["director"] = ", ".join(c["name"] for c in makers)[:200]
            data["runtime"] = d.get("runtime") or None
        else:
            data["director"] = ", ".join(c["name"] for c in makers)[:200]
            data["seasons"] = d.get("number_of_seasons") or None
            # Dizilerde süre bir bölümün süresidir
            data["runtime"] = (d.get("episode_run_time") or [None])[0] or (d.get("last_episode_to_air") or {}).get("runtime") or None
            ended = d.get("status") in ("Ended", "Canceled")
            data["end_year"] = _year(d.get("last_air_date")) if ended else None
    return data


# ---------------------------------------------------------------- veritabanına yazma

_genre_cache = {}


def genres_for(ids):
    names = {n for i in ids for n in GENRES.get(i, [])}
    out = []
    for n in sorted(names):
        if n not in _genre_cache:
            _genre_cache[n] = Genre.objects.get_or_create(name=n)[0]
        out.append(_genre_cache[n])
    return out


def find_existing(kind, data):
    """TMDB kimliği olmayan (elle/seed ile eklenmiş) aynı yapımı ad + yıl ile bulur."""
    year = data.get("year")
    if not year:
        return None
    wanted = {tr_normalize(data["name"]), tr_normalize(data.get("original_name"))} - {""}
    for t in Title.objects.filter(kind=kind, tmdb_id__isnull=True, year__in=[year - 1, year, year + 1]):
        if {tr_normalize(n) for n in [t.name, t.original_name, *t.aka.split("|")]} & wanted:
            return t
    return None


def upsert(kind, tmdb_id, data, full=False, match=True):
    """Yapımı ekler/günceller. match=False: TMDB kimliği olmayan kayıtlarla ad eşleştirmesi yapma (toplu içe aktarmada hız için)."""
    title = Title.objects.filter(kind=kind, tmdb_id=tmdb_id).first() or (find_existing(kind, data) if match else None)
    if title is None:
        title = Title(kind=kind)
    title.tmdb_id = tmdb_id
    genre_ids = data.pop("genre_ids", [])
    credits = data.pop("_credits", None)
    if title.pk and data.get("name") and data["name"] != title.name:
        title.add_aka(title.name)  # eski (ör. Türkçe) ad aramada bulunmaya devam etsin
    for field, value in data.items():
        if value in ("", None) and getattr(title, field) not in ("", None):
            # Boş TMDB değeri dolu bilgiyi silmesin. İstisna: devam eden dizide bitiş yılı gerçekten boş.
            if not (full and field == "end_year"):
                continue
        setattr(title, field, value)
    if full:
        title.tmdb_synced_at = timezone.now()
    if title.slug and not has_latin(title.slug) and has_latin(title.name):
        title.slug = ""  # Japonca adla açılmış, yalnız yıldan oluşan adres (ör. /y/1990/) okunur adla yeniden kurulsun
    title.save()
    if genre_ids:
        title.genres.set(genres_for(genre_ids))
    if credits is not None:
        save_credits(title, credits)
    return title


def save_credits(title, credits):
    """Yapımın yönetmen/yaratıcı ve oyuncu kayıtlarını TMDB kişi kimlikleriyle yeniden yazar."""
    names = {pid: name[:200] for pid, name, _, _ in credits}
    people = {p.tmdb_id: p for p in Person.objects.filter(tmdb_id__in=names)}
    missing = [Person(tmdb_id=pid, name=name) for pid, name in names.items() if pid not in people]
    if missing:
        Person.objects.bulk_create(missing, ignore_conflicts=True)
        people = {p.tmdb_id: p for p in Person.objects.filter(tmdb_id__in=names)}
    renamed = [p for p in people.values() if p.name != names[p.tmdb_id]]
    for p in renamed:
        p.name = names[p.tmdb_id]
    if renamed:
        Person.objects.bulk_update(renamed, ["name"])
    Credit.objects.filter(title=title).delete()
    seen, rows = set(), []
    for pid, _, role, order in credits:
        if (pid, role) not in seen:
            seen.add((pid, role))
            rows.append(Credit(title=title, person=people[pid], role=role, order=order))
    Credit.objects.bulk_create(rows)


_LATIN = re.compile(r"[A-Za-z]")


def has_latin(text):
    """Adda Latin harf var mı? (Türkçe çevirisi olmayan Japonca/Korece adlar için İngilizcesine bakılır.)"""
    return bool(_LATIN.search(text or ""))


def fetch_detail(kind, tmdb_id):
    d = get(f"/{PATH[kind]}/{tmdb_id}", append_to_response="credits")
    key = "title" if kind == Title.FILM else "name"
    if not d.get("overview") or not has_latin(d.get(key)):  # Türkçe özet ya da okunur ad yoksa İngilizcesini kullan
        try:
            en = get(f"/{PATH[kind]}/{tmdb_id}", language="en-US")
            if not d.get("overview"):
                d["overview"] = en.get("overview", "")
                d["tagline"] = d.get("tagline") or en.get("tagline", "")
            if not has_latin(d.get(key)) and has_latin(en.get(key)):
                d[key] = en[key]  # özgün (Japonca) ad original_name olarak kalır, aramada bulunur
        except TMDBError:
            pass
    return parse(kind, d)


def import_title(kind, tmdb_id):
    """Tek bir yapımı tüm ayrıntılarıyla içe aktarır (veya günceller)."""
    return upsert(kind, tmdb_id, fetch_detail(kind, tmdb_id), full=True)


def is_stale(title):
    """Ayrıntısı hiç çekilmemiş ya da TMDB_REFRESH_DAYS günden eski mi? (TMDB: en fazla 6 ay saklama)"""
    if not title.tmdb_synced_at:
        return True
    return title.tmdb_synced_at < timezone.now() - timedelta(days=settings.TMDB_REFRESH_DAYS)


def in_use(title):
    """Yapım herhangi bir kullanıcı içeriğinde (puan, inceleme, liste, favori, izleme listesi) geçiyor mu?"""
    return any(rel.exists() for rel in (title.states, title.reviews, title.list_items,
                                         title.favorited, title.watchlisted))


def enrich(title, force=False):
    """Liste verisiyle eklenmiş ya da verisi eskimiş bir yapımın ayrıntılarını TMDB'den (yeniden) çeker."""
    if not (enabled() and title.tmdb_id) or not (force or is_stale(title)):
        return title
    try:
        return import_title(title.kind, title.tmdb_id)
    except TMDBError as e:
        log.warning("TMDB zenginleştirme başarısız (%s): %s", title, e)
        return title


# ---------------------------------------------------------------- arama

def search(q, limit=10):
    """TMDB'de film + dizi arar. Sonuçlar 10 dk önbelleğe alınır."""
    if not (enabled() and q):
        return []
    key = "tmdb:search:" + hashlib.md5(tr_normalize(q)[:100].encode()).hexdigest()
    results = cache.get(key)
    if results is None:
        try:
            raw = get("/search/multi", query=q, include_adult="false").get("results", [])
        except TMDBError as e:
            log.warning("TMDB arama başarısız: %s", e)
            return []
        results = []
        for r in raw:
            kind = KIND.get(r.get("media_type"))
            if kind:
                data = parse(kind, r)
                results.append({"kind": kind, "tmdb_id": r["id"], **data})
        results.sort(key=lambda r: (not r["poster_url"], -r["popularity"]))
        cache.set(key, results, 600)
    return results[:limit]


def remote_results(q, exclude_titles=(), limit=8):
    """Yerelde olmayan TMDB sonuçlarını, şablonda afiş olarak gösterilebilecek kaydedilmemiş Title nesneleri olarak döndürür."""
    have = {(t.kind, t.tmdb_id) for t in exclude_titles if t.tmdb_id}
    found = search(q, limit=20)
    known = set(
        Title.objects.filter(tmdb_id__in=[r["tmdb_id"] for r in found]).values_list("kind", "tmdb_id")
    ) | have
    out = []
    for r in found:
        if (r["kind"], r["tmdb_id"]) in known:
            continue
        t = Title(kind=r["kind"], tmdb_id=r["tmdb_id"], name=r["name"], year=r["year"],
                  poster_url=r["poster_url"], slug=f"tmdb-{r['kind']}-{r['tmdb_id']}")
        t.is_remote = True
        out.append(t)
        if len(out) >= limit:
            break
    return out


# ---------------------------------------------------------------- toplu içe aktarma

# Liste kaynakları. TMDB her listede en fazla 500 sayfa (10.000 yapım) verir.
SOURCES = {
    "popular": [(Title.FILM, "/movie/popular", {}), (Title.SERIES, "/tv/popular", {})],
    "top_rated": [(Title.FILM, "/movie/top_rated", {}), (Title.SERIES, "/tv/top_rated", {})],
    "trending": [(Title.FILM, "/trending/movie/week", {}), (Title.SERIES, "/trending/tv/week", {})],
    "now": [(Title.FILM, "/movie/now_playing", {}), (Title.SERIES, "/tv/on_the_air", {})],
    # Tüm zamanların en çok izlenenleri için: en çok oy alanlar
    "most_voted": [(Title.FILM, "/discover/movie", {"sort_by": "vote_count.desc"}),
                   (Title.SERIES, "/discover/tv", {"sort_by": "vote_count.desc"})],
}


def _page_items(kind, resp):
    return [(kind, r["id"], parse(kind, r)) for r in resp.get("results", []) if not r.get("adult")]


def fetch_list(kind, path, params, max_pages, workers=8):
    """Bir listenin sayfalarını paralel çeker; her sayfa için [(kind, tmdb_id, data), ...] üretir."""
    first = get(path, page=1, **params)
    yield _page_items(kind, first)
    last = min(first.get("total_pages", 1), max_pages, 500)
    if last < 2:
        return
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(get, path, page=p, **params) for p in range(2, last + 1)]
        try:
            for fut in as_completed(futures):
                try:
                    yield _page_items(kind, fut.result())
                except TMDBNotFound:
                    continue
        finally:  # tüketici erken durursa (hedefe ulaşıldı) bekleyen istekleri iptal et
            for f in futures:
                f.cancel()


def year_specs(from_year, to_year, min_votes):
    """Yıl yıl derin tarama: her yılın en çok oy alan filmleri ve dizileri (yakın yıllardan geriye)."""
    base = {"sort_by": "vote_count.desc", "include_adult": "false", "vote_count.gte": min_votes}
    for y in range(to_year, from_year - 1, -1):
        yield y, Title.FILM, "/discover/movie", {**base, "primary_release_year": y}
        yield y, Title.SERIES, "/discover/tv", {**base, "first_air_date_year": y}


# Oy sayısı kademeleri: en çok bilinen/sevilenden daha az bilinene doğru
VOTE_TIERS = [
    (10000, None), (5000, 9999), (3000, 4999), (2000, 2999), (1500, 1999), (1000, 1499),
    (700, 999), (500, 699), (400, 499), (300, 399), (250, 299), (200, 249), (150, 199),
    (120, 149), (100, 119), (80, 99), (65, 79), (50, 64), (40, 49), (30, 39), (25, 29),
    (20, 24), (15, 19), (12, 14), (10, 11), (8, 9), (6, 7), (5, 5),
]
DATE_FIELD = {Title.FILM: "primary_release_date", Title.SERIES: "first_air_date"}


ANIME_FILTER = {"with_genres": ANIMATION, "with_original_language": "ja"}


def vote_tier_specs(kind, lo, hi, first_year=1870, last_year=None, extra=None):
    """Bir oy kademesi için discover sorguları. TMDB 500 sayfa (10.000 sonuç) sınırını aşanları yıl aralıklarına böler.
    extra: ek discover filtreleri (ör. ANIME_FILTER)."""
    last_year = last_year or current_year() + 2
    path = "/discover/movie" if kind == Title.FILM else "/discover/tv"
    params = {"sort_by": "vote_count.desc", "include_adult": "false", "vote_count.gte": lo, **(extra or {})}
    if hi is not None:
        params["vote_count.lte"] = hi

    def ranged(a, b):
        f = DATE_FIELD[kind]
        return {**params, f"{f}.gte": f"{a}-01-01", f"{f}.lte": f"{b}-12-31"}

    stack = [(first_year, last_year)]
    while stack:
        a, b = stack.pop()
        spec = ranged(a, b) if (a, b) != (first_year, last_year) else params
        total = get(path, page=1, **spec).get("total_pages", 0)
        if total > 500 and b > a:
            mid = (a + b) // 2
            stack += [(a, mid), (mid + 1, b)]  # yeni yıllar önce işlensin diye sona eklenen önce çıkar
        elif total:
            yield path, spec


def current_year():
    return date.today().year


def match_existing(title):
    """TMDB kimliği olmayan bir yapımı TMDB'de arayıp eşleştirir."""
    query = title.original_name or title.name
    path = "/search/movie" if title.kind == Title.FILM else "/search/tv"
    params = {"query": query}
    if title.year:
        params["year" if title.kind == Title.FILM else "first_air_date_year"] = title.year
    results = get(path, **params).get("results", [])
    if not results and title.original_name:
        params["query"] = title.name
        results = get(path, **params).get("results", [])
    if not results:
        return None
    best = max(results[:5], key=lambda r: r.get("vote_count", 0))
    data = fetch_detail(title.kind, best["id"])
    if Title.objects.filter(kind=title.kind, tmdb_id=best["id"]).exclude(pk=title.pk).exists():
        return None  # başka bir kayıt zaten bu yapım
    # Elle eklenmiş kayda doğrudan yaz (ad farklı olsa bile)
    title.tmdb_id = best["id"]
    title.save(update_fields=["tmdb_id"])
    return upsert(title.kind, best["id"], data, full=True)
