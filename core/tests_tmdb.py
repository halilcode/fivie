"""TMDB entegrasyonu testleri. Ağ kullanılmaz; core.tmdb.get sahte yanıtlarla değiştirilir."""

from datetime import timedelta
from io import StringIO
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from . import tmdb
from .models import ListItem, Review, Title, TitleState, UserList

MOVIE_550_LIST = {"id": 550, "title": "Dövüş Kulübü", "original_title": "Fight Club", "release_date": "1999-10-15",
                  "overview": "Uykusuzluk çeken bir adam…", "poster_path": "/fc.jpg", "backdrop_path": "/fcb.jpg",
                  "popularity": 61.2, "genre_ids": [18, 53], "media_type": "movie"}
MOVIE_550_DETAIL = {**MOVIE_550_LIST, "genres": [{"id": 18, "name": "Dram"}], "runtime": 139, "tagline": "Kuralları biliyorsun.",
                    "production_countries": [{"iso_3166_1": "US", "name": "United States of America"}],
                    "credits": {"cast": [{"id": 287, "name": "Brad Pitt"}, {"id": 819, "name": "Edward Norton"}],
                                "crew": [{"id": 7467, "name": "David Fincher", "job": "Director"}, {"id": 1, "name": "X", "job": "Writer"}]}}
INTERSTELLAR_LIST = {"id": 157336, "title": "Yıldızlararası", "original_title": "Interstellar", "release_date": "2014-11-05",
                     "overview": "Uzay yolculuğu…", "poster_path": "/is.jpg", "popularity": 90.0, "genre_ids": [12, 18, 878]}
BB_LIST = {"id": 1396, "name": "Breaking Bad", "original_name": "Breaking Bad", "first_air_date": "2008-01-20",
           "overview": "", "poster_path": "/bb.jpg", "popularity": 300.0, "genre_ids": [18, 80], "origin_country": ["US"]}
BB_DETAIL = {**BB_LIST, "genres": [{"id": 18}, {"id": 80}], "number_of_seasons": 5, "status": "Ended",
             "last_air_date": "2013-09-29", "created_by": [{"id": 66633, "name": "Vince Gilligan"}],
             "credits": {"cast": [{"id": 17419, "name": "Bryan Cranston"}], "crew": []}}
DARK_SERIES = {"id": 999, "name": "Yeni Dizi", "first_air_date": "2024-03-01", "overview": "x", "poster_path": "/n.jpg",
               "popularity": 5.0, "genre_ids": [10765], "origin_country": ["TR"], "media_type": "tv"}


def fake_get(path, **params):
    lang = params.get("language", "tr-TR")
    routes = {
        "/movie/popular": {"results": [MOVIE_550_LIST, INTERSTELLAR_LIST], "total_pages": 1},
        "/tv/popular": {"results": [BB_LIST, DARK_SERIES], "total_pages": 1},
        "/movie/550": MOVIE_550_DETAIL,
        "/tv/1396": BB_DETAIL if lang == "tr-TR" else {**BB_DETAIL, "overview": "A chemistry teacher…"},
        "/tv/999": {**DARK_SERIES, "number_of_seasons": 1, "status": "Returning Series", "created_by": [],
                    "credits": {"cast": [], "crew": []}},
        "/search/multi": {"results": [MOVIE_550_LIST, {"id": 1, "media_type": "person", "name": "Kişi"}]},
        "/discover/movie": {"results": [MOVIE_550_LIST], "total_pages": 1},
        "/discover/tv": {"results": [DARK_SERIES], "total_pages": 1},
        "/search/movie": {"results": []},
        "/search/tv": {"results": []},
    }
    if path not in routes:
        raise tmdb.TMDBNotFound(path)
    return routes[path]


@override_settings(TMDB_API_KEY="test-key")
@mock.patch("core.tmdb.get", side_effect=fake_get)
class TMDBTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed", stdout=StringIO())
        cls.user = get_user_model().objects.create_user("tester", password="test-pass-123")

    def setUp(self):
        cache.clear()
        tmdb._genre_cache.clear()

    def test_parse_movie_and_series_detail(self, _):
        m = tmdb.parse(Title.FILM, MOVIE_550_DETAIL)
        self.assertEqual((m["name"], m["original_name"], m["year"], m["runtime"]), ("Dövüş Kulübü", "Fight Club", 1999, 139))
        self.assertEqual((m["director"], m["country"]), ("David Fincher", "ABD"))
        self.assertTrue(m["poster_url"].endswith("/w500/fc.jpg"))
        s = tmdb.parse(Title.SERIES, BB_DETAIL)
        self.assertEqual((s["seasons"], s["end_year"], s["director"], s["original_name"]), (5, 2013, "Vince Gilligan", ""))
        self.assertEqual(m["_credits"], [(7467, "David Fincher", "director", 0), (287, "Brad Pitt", "cast", 0),
                                         (819, "Edward Norton", "cast", 1)])
        self.assertEqual(s["_credits"], [(66633, "Vince Gilligan", "creator", 0), (17419, "Bryan Cranston", "cast", 0)])

    def test_details_store_people_with_tmdb_ids(self, _):
        from .models import Credit
        t = tmdb.import_title(Title.FILM, 550)
        self.assertEqual([(c.person.tmdb_id, c.role) for c in t.credits.select_related("person")],
                         [(7467, "director"), (287, "cast"), (819, "cast")])
        call_command("tmdb_import", "--credits", stdout=StringIO())  # eksikleri tamamlar, varolanları bozmaz
        self.assertEqual(Credit.objects.filter(title=t).count(), 3)

    def test_bulk_import_links_seed_titles_instead_of_duplicating(self, _):
        before = Title.objects.count()
        call_command("tmdb_import", "--sources", "popular", "--pages", "1", stdout=StringIO())
        inter = Title.objects.get(original_name="Interstellar")
        self.assertEqual(inter.tmdb_id, 157336)
        self.assertIn("/w500/is.jpg", inter.poster_url)
        self.assertEqual(Title.objects.filter(name="Breaking Bad").count(), 1)
        self.assertEqual(Title.objects.get(name="Breaking Bad").tmdb_id, 1396)
        self.assertEqual(Title.objects.count(), before + 2)  # Dövüş Kulübü + Yeni Dizi
        new_series = Title.objects.get(tmdb_id=999)
        self.assertEqual(sorted(g.name for g in new_series.genres.all()), ["Bilim Kurgu", "Fantastik"])
        self.assertIsNone(new_series.tmdb_synced_at)

    def test_by_year_scan_then_details(self, get):
        call_command("tmdb_import", "--sources", "--by-year", "--from-year", "1999", "--to-year", "1999", stdout=StringIO())
        discover = [c for c in get.call_args_list if c.args[0] == "/discover/movie"]
        self.assertEqual(discover[0].kwargs["primary_release_year"], 1999)
        self.assertEqual(discover[0].kwargs["sort_by"], "vote_count.desc")
        t = Title.objects.get(kind=Title.FILM, tmdb_id=550)
        self.assertIsNone(t.tmdb_synced_at)
        call_command("tmdb_import", "--details", stdout=StringIO())
        t.refresh_from_db()
        self.assertEqual(t.director, "David Fincher")

    def test_by_votes_starts_from_most_voted_and_stops_at_target(self, get):
        target = Title.objects.count() + 1
        call_command("tmdb_import", "--sources", "--by-votes", "--target", str(target), stdout=StringIO())
        self.assertEqual(Title.objects.count(), target)  # Dövüş Kulübü eklendi, sonra durdu
        discover = [c.kwargs for c in get.call_args_list if c.args[0].startswith("/discover/")]
        self.assertEqual(discover[0]["vote_count.gte"], 10000)  # en çok oy alan kademeden başladı
        self.assertNotIn("vote_count.lte", discover[0])
        self.assertTrue(all(d["vote_count.gte"] == 10000 for d in discover))  # alt kademelere inmeden durdu

    def test_vote_tier_splits_queries_over_10000_results(self, get):
        def big(path, **params):  # tarih aralığı yoksa 600 sayfa, aralık 1950'den genişse 501, değilse 3
            gte = params.get("primary_release_date.gte")
            if not gte:
                return {"total_pages": 600}
            return {"total_pages": 501 if int(params["primary_release_date.lte"][:4]) - int(gte[:4]) > 60 else 3}
        get.side_effect = big
        specs = list(tmdb.vote_tier_specs(Title.FILM, 100, 199, first_year=1900, last_year=2027))
        self.assertGreater(len(specs), 1)
        years = [(int(p["primary_release_date.gte"][:4]), int(p["primary_release_date.lte"][:4])) for _, p in specs]
        self.assertEqual(min(a for a, _ in years), 1900)
        self.assertEqual(max(b for _, b in years), 2027)
        self.assertGreater(years[0][0], years[-1][0])  # yeni yıllar önce
        self.assertTrue(all(p["vote_count.lte"] == 199 for _, p in specs))

    def test_title_page_enriches_lite_titles(self, _):
        call_command("tmdb_import", "--sources", "popular", "--pages", "1", stdout=StringIO())
        t = Title.objects.get(tmdb_id=550, kind=Title.FILM)
        self.assertEqual(t.director, "")
        r = self.client.get(t.get_absolute_url())
        self.assertContains(r, "David Fincher")
        self.assertContains(r, "Kuralları biliyorsun.")
        t.refresh_from_db()
        self.assertIsNotNone(t.tmdb_synced_at)

    def test_renamed_title_keeps_old_name_and_filled_fields(self, _):
        old = Title.objects.create(kind=Title.FILM, name="Dövüşçüler", original_name="Fight Club", year=1999,
                                   director="D. Fincher", tagline="Eski slogan")
        with mock.patch.dict(MOVIE_550_DETAIL, {"title": "‎Dövüş Kulübü‎", "tagline": ""}):
            t = tmdb.import_title(Title.FILM, 550)
        self.assertEqual(t.pk, old.pk)
        self.assertEqual(t.name, "Dövüş Kulübü")  # görünmez karakterler temizlendi
        self.assertEqual(t.tagline, "Eski slogan")  # boş TMDB değeri dolu alanı ezmedi
        self.assertEqual([x.pk for x in Title.objects.search("dövüşçüler")], [old.pk])

    def test_english_overview_fallback(self, _):
        t = tmdb.import_title(Title.SERIES, 1396)
        self.assertEqual(t.overview, "A chemistry teacher…")

    def test_search_shows_remote_and_open_imports_once(self, _):
        r = self.client.get(reverse("search"), {"q": "dövüş"}, HTTP_HX_REQUEST="true")
        url = reverse("tmdb_open", args=["film", 550])
        self.assertContains(r, url)
        self.assertContains(r, "TMDB'den ekle")
        r = self.client.get(url)
        t = Title.objects.get(tmdb_id=550, kind=Title.FILM)
        self.assertRedirects(r, t.get_absolute_url())
        self.client.get(url)
        self.assertEqual(Title.objects.filter(tmdb_id=550).count(), 1)
        # artık yerelde var: TMDB bölümünde tekrar çıkmaz
        r = self.client.get(reverse("search"), {"q": "dövüş"})
        self.assertNotContains(r, "TMDB'de bulunanlar")

    def test_add_remote_title_to_list(self, _):
        self.client.force_login(self.user)
        lst = UserList.objects.create(user=self.user, name="Deneme")
        self.client.post(reverse("list_add", args=[lst.pk]), {"tmdb": "film:550", "next": "edit"})
        self.assertEqual(ListItem.objects.get(list=lst).title.name, "Dövüş Kulübü")

    @override_settings(TMDB_API_KEY="")
    def test_without_key_site_still_works(self, get):
        self.assertEqual(self.client.get(reverse("search"), {"q": "dövüş"}).status_code, 200)
        self.assertEqual(self.client.get(reverse("tmdb_open", args=["film", 550])).status_code, 404)
        get.assert_not_called()

    def test_refresh_updates_stale_and_removes_unused_deleted_titles(self, _):
        old = timezone.now() - timedelta(days=200)
        fresh = timezone.now() - timedelta(days=10)
        stale = Title.objects.create(kind=Title.FILM, name="Eski Ad", year=1999, tmdb_id=550, tmdb_synced_at=old)
        recent = Title.objects.create(kind=Title.SERIES, name="Taze", year=2008, tmdb_id=1396, tmdb_synced_at=fresh)
        gone = Title.objects.create(kind=Title.FILM, name="TMDB'den silinmiş", year=2001, tmdb_id=777, tmdb_synced_at=old)
        gone_used = Title.objects.create(kind=Title.FILM, name="Silinmiş ama puanlı", year=2002, tmdb_id=778,
                                         tmdb_synced_at=old)
        TitleState.objects.create(user=self.user, title=gone_used, rating=8)

        call_command("tmdb_import", "--refresh", stdout=StringIO())

        stale.refresh_from_db()
        self.assertEqual(stale.director, "David Fincher")
        self.assertGreater(stale.tmdb_synced_at, fresh)
        recent.refresh_from_db()
        self.assertEqual(recent.tmdb_synced_at, fresh)  # 150 günden yeni: dokunulmadı
        self.assertFalse(Title.objects.filter(pk=gone.pk).exists())
        self.assertTrue(Title.objects.filter(pk=gone_used.pk).exists())  # kullanıcı verisi kaybolmasın

    def test_title_page_refreshes_stale_data(self, _):
        t = Title.objects.create(kind=Title.FILM, name="Dövüş Kulübü", year=1999, tmdb_id=550,
                                 tmdb_synced_at=timezone.now() - timedelta(days=200))
        self.assertContains(self.client.get(t.get_absolute_url()), "David Fincher")


class SiteInfoTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed", stdout=StringIO())

    @override_settings(CONTACT_EMAIL="iletisim@example.com")
    def test_about_page_has_tmdb_attribution_and_contact(self):
        r = self.client.get(reverse("about"))
        self.assertContains(r, "is not endorsed, certified, or otherwise approved by TMDB")
        self.assertContains(r, "themoviedb.org/assets/v4/logos/v2/blue_square_2")
        self.assertContains(r, "mailto:iletisim@example.com")
        home = self.client.get(reverse("home"))
        self.assertContains(home, "themoviedb.org/assets/v4/logos/v2/blue_short")
        self.assertContains(home, reverse("about"))

    def test_demo_sil_only_removes_passwordless_demo_users(self):
        User = get_user_model()
        demo_reviews = Review.objects.filter(user__username="selin").count()
        self.assertGreater(demo_reviews, 0)
        # aynı adı taşıyan gerçek bir kullanıcı olsaydı dokunulmamalı: mert'e şifre ver
        mert = User.objects.get(username="mert")
        mert.set_password("gercek-sifre-123")
        mert.save()

        out = StringIO()
        call_command("demo_sil", stdout=out)
        self.assertIn("Hiçbir şey silinmedi", out.getvalue())
        self.assertTrue(User.objects.filter(username="selin").exists())

        call_command("demo_sil", "--onay", stdout=StringIO())
        self.assertFalse(User.objects.filter(username="selin").exists())
        self.assertFalse(Review.objects.filter(user__username="selin").exists())
        self.assertTrue(User.objects.filter(username="mert").exists())
        self.assertTrue(Title.objects.exists())


class AnimeFlagTests(TestCase):
    def test_parse_marks_japanese_animation(self):
        from core import tmdb
        from core.models import Title
        tv = {"id": 1, "name": "X", "genre_ids": [16, 10759], "original_language": "ja", "origin_country": ["JP"]}
        self.assertTrue(tmdb.parse(Title.SERIES, tv)["is_anime"])
        film = {"id": 2, "title": "Y", "genre_ids": [16], "original_language": "ja"}  # film listelerinde ülke yok
        self.assertTrue(tmdb.parse(Title.FILM, film)["is_anime"])
        western = {"id": 3, "title": "Z", "genre_ids": [16], "original_language": "en", "origin_country": ["US"]}
        self.assertFalse(tmdb.parse(Title.FILM, western)["is_anime"])
        live = {"id": 4, "name": "W", "genre_ids": [18], "original_language": "ja", "origin_country": ["JP"]}
        self.assertFalse(tmdb.parse(Title.SERIES, live)["is_anime"])
        self.assertNotIn("is_anime", tmdb.parse(Title.FILM, {"id": 5, "title": "Q"}))  # bilgi yoksa dokunma


class ReadableNameTests(TestCase):
    """Türkçe adı olmayan (Japonca) yapımlar İngilizce adla görünür; Japonca ad aramada kalır, adres okunur olur."""

    def test_detail_uses_english_name_and_fixes_slug(self):
        from core import tmdb
        from core.models import Title
        t = Title.objects.create(name="ちびまる子ちゃん", kind=Title.SERIES, year=1990, tmdb_id=777)
        self.assertNotRegex(t.slug, "[a-z]")
        tr = {"id": 777, "name": "ちびまる子ちゃん", "original_name": "ちびまる子ちゃん", "overview": "",
              "genre_ids": [16], "original_language": "ja", "origin_country": ["JP"], "credits": {"cast": [], "crew": []}}
        en = {"id": 777, "name": "Chibi Maruko-chan", "overview": "A girl."}
        with mock.patch.object(tmdb, "get", side_effect=lambda path, **p: en if p.get("language") == "en-US" else tr):
            data = tmdb.fetch_detail(Title.SERIES, 777)
        t = tmdb.upsert(Title.SERIES, 777, data, full=True)
        self.assertEqual(t.name, "Chibi Maruko-chan")
        self.assertEqual(t.original_name, "ちびまる子ちゃん")
        self.assertEqual(t.overview, "A girl.")
        self.assertTrue(t.is_anime)
        self.assertEqual(t.slug, "chibi-maruko-chan-1990")
