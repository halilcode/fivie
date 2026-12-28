import base64
import json
import random
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse

from . import twin, twin_geo
from .management.commands.twin_world import POINTS, Shapes
from .models import Genre, Title, TitleState, WatchlistItem

User = get_user_model()


def film(name, genres=(), votes=1000, **kw):
    t = Title.objects.create(name=name, kind=kw.pop("kind", Title.FILM), poster_url=kw.pop("poster_url", f"https://e.x/w500/{name}.jpg"),
                             vote_count=votes, popularity=votes / 100, **kw)
    t.genres.set(genres)
    return t


class TwinTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user("ikiz", password="x-pass-123")
        cls.drama, cls.crime, cls.scifi = (Genre.objects.create(name=n) for n in ("Dram", "Suç", "Bilim Kurgu"))
        cls.picks = [film(f"Sevdiğim {i}", [cls.drama, cls.crime], year=2000 + i) for i in range(6)]
        for i, t in enumerate(cls.picks):
            TitleState.objects.create(user=cls.user, title=t, watched=True, rating=10 - i)
        cls.candidates = [film(f"Öneri {i}", [cls.drama, cls.crime], votes=2000 + i, year=2003) for i in range(8)]
        cls.series = film("Dram Dizisi", [cls.drama, cls.crime], kind=Title.SERIES, votes=5000)
        cls.anime = film("Dram Animesi", [cls.drama, cls.crime], votes=5000, is_anime=True)
        cls.no_poster = film("Afişsiz Dram", [cls.drama, cls.crime], votes=9000, poster_url="")
        cls.listed = film("İzleyeceğim Dram", [cls.drama, cls.crime], votes=9000)
        WatchlistItem.objects.create(user=cls.user, title=cls.listed)
        cls.rated = film("Puanladığım Dram", [cls.drama, cls.crime], votes=9000)
        TitleState.objects.create(user=cls.user, title=cls.rated, rating=6)

    def setUp(self):
        cache.clear()
        self.client.force_login(self.user)

    def ids(self, titles):
        return [t.id for t in titles]


class TwinPageTests(TwinTestCase):
    def test_nav_has_twin_button(self):
        html = self.client.get(reverse("home")).content.decode()
        self.assertIn(f'href="{reverse("twin")}"', html)
        self.assertIn("İzleme İkizini Bul", html)

    def test_guest_sees_login_call(self):
        self.client.logout()
        r = self.client.get(reverse("twin"))
        self.assertContains(r, f'{reverse("login")}?next=/izleme-ikizi/')
        self.assertNotContains(r, "data-start")

    def test_needs_five_watched(self):
        other = User.objects.create_user("yeni", password="x-pass-123")
        for t in self.picks[:2]:
            TitleState.objects.create(user=other, title=t, watched=True)
        self.client.force_login(other)
        r = self.client.get(reverse("twin"))
        self.assertContains(r, "en az 5 yapımı")
        self.assertContains(r, "Şu an 2 tane var")
        self.assertNotContains(r, "data-start")

    def test_page_lists_watched_titles_best_rated_first(self):
        r = self.client.get(reverse("twin"))
        self.assertContains(r, "data-start")
        data = json.loads(r.content.decode().split('<script id="twin-data" type="application/json">', 1)[1].split("</script>", 1)[0])
        self.assertEqual([w["name"] for w in data["watched"]], [t.name for t in self.picks])
        self.assertEqual(data["watched"][0]["poster"], self.picks[0].poster_small)
        self.assertTrue(data["rain"] and all("/w154/" in u for u in data["rain"]))
        self.assertLessEqual(len(data["rain"]), 40)
        self.assertNotIn(self.rated.name, [w["name"] for w in data["watched"]])  # puanlı ama izlenmemiş


class TwinFindTests(TwinTestCase):
    def find(self, ids):
        return self.client.post(reverse("twin_find"), {"ids": ids})

    def test_finds_place_and_new_recommendations(self):
        r = self.find(self.ids(self.picks[:5]))
        self.assertEqual(r.status_code, 200)
        data = r.json()
        p = data["place"]
        self.assertIn((p["il"], p["ilce"], p["lat"], p["lon"]), twin.PLACES)
        self.assertEqual(p["label"], f"{p['il']} Merkez" if p["ilce"] == "Merkez" else f"{p['ilce']}, {p['il']}")
        recs = data["recs"]
        self.assertEqual(len(recs), twin.RECS)
        self.assertTrue({r["id"] for r in recs} <= set(self.ids(self.candidates)))  # dizi, anime, afişsiz, görülmüşler yok
        self.assertTrue(all(r["kind"] == "Film" and "/w342/" in r["poster"] for r in recs))
        self.assertEqual(recs[0]["genres"], ["Dram", "Suç"])
        self.assertEqual(recs[0]["url"], Title.objects.get(id=recs[0]["id"]).get_absolute_url())

    def test_same_picks_same_result(self):
        ids = self.ids(self.picks[:5])
        first = self.find(ids).json()
        self.assertEqual(self.find(list(reversed(ids))).json(), first)

    def test_rejects_wrong_picks(self):
        self.assertEqual(self.find(self.ids(self.picks[:4])).status_code, 400)
        self.assertEqual(self.find(self.ids(self.picks[:4]) * 2).status_code, 400)  # aynı yapım iki kez
        self.assertEqual(self.find(self.ids(self.picks[:4]) + [self.candidates[0].id]).status_code, 400)  # izlemediği
        self.assertEqual(self.find(["bir", "iki", "üç", "dört", "beş"]).status_code, 400)
        self.assertEqual(self.client.get(reverse("twin_find")).status_code, 405)

    def test_guest_is_sent_to_login(self):
        self.client.logout()
        r = self.find(self.ids(self.picks[:5]))
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r["Location"].startswith(reverse("login")))

    def test_too_many_tries(self):
        with mock.patch("core.views.throttle.over", return_value=True):
            self.assertEqual(self.find(self.ids(self.picks[:5])).status_code, 429)

    def test_series_picks_get_series(self):
        shows = [film(f"Dizi {i}", [self.drama], kind=Title.SERIES, votes=500) for i in range(5)]
        for t in shows:
            TitleState.objects.create(user=self.user, title=t, watched=True)
        recs = self.find(self.ids(shows)).json()["recs"]
        self.assertEqual([r["id"] for r in recs], [self.series.id])  # tek uygun dizi


class TwinRecommendTests(TwinTestCase):
    def test_no_two_from_same_series_or_director(self):
        family = [film(f"Yüzük Serisi: Bölüm {i}", [self.drama, self.crime], votes=50000) for i in range(4)]
        same_director = [film(f"Usta İşi {i}", [self.drama, self.crime], votes=40000, director="Aynı Yönetmen") for i in range(4)]
        picks = list(Title.objects.filter(id__in=self.ids(self.picks[:5])).prefetch_related("genres"))
        for seed in range(25):
            recs = twin.recommend(self.user, picks, random.Random(seed))
            self.assertEqual(len(recs), twin.RECS)
            self.assertLessEqual(sum(t in family for t in recs), 1)
            self.assertLessEqual(sum(t in same_director for t in recs), 1)

    def test_recommendations_lean_on_different_picks(self):
        other = User.objects.create_user("dagitik", password="x-pass-123")
        comedy, horror = Genre.objects.create(name="Komedi"), Genre.objects.create(name="Korku")
        chosen = [film(f"Uzay {i}", [self.scifi]) for i in range(3)] + [film("Gülmece", [comedy]), film("Korkunç", [horror])]
        for t in chosen:
            TitleState.objects.create(user=other, title=t, watched=True)
        space = [film(f"Yıldız Savaşı Bölüm {i}", [self.scifi], votes=90000) for i in range(6)]
        picks = list(Title.objects.filter(id__in=self.ids(chosen)).prefetch_related("genres"))
        for seed in range(10):
            recs = twin.recommend(other, picks, random.Random(seed))
            self.assertEqual(len(recs), twin.RECS)
            self.assertEqual(sum(t in space for t in recs), 1)  # bilim kurgu çok güçlü ama üçü de ondan değil
            sources = [t.because.id for t in recs if t.because]
            self.assertEqual(len(sources), len(set(sources)))
        data = twin.rec_json(next(t for t in recs if t in space))
        self.assertTrue(data["because"]["name"].startswith("Uzay"))
        self.assertIn("/w92/", data["because"]["poster"])

    def test_nothing_left_to_recommend(self):
        Title.objects.exclude(id__in=TitleState.objects.filter(user=self.user).values("title_id")).delete()
        picks = list(Title.objects.filter(id__in=self.ids(self.picks[:5])).prefetch_related("genres"))
        self.assertEqual(twin.recommend(self.user, picks, random.Random(1)), [])


class TwinSaveTests(TwinTestCase):
    def save(self, ids, **extra):
        return self.client.post(reverse("twin_save"), {"ids": ids, **extra})

    def test_save_and_remove(self):
        a, b = self.candidates[:2]
        r = self.save([a.id, b.id])
        self.assertEqual(sorted(r.json()["saved"]), sorted([a.id, b.id]))
        self.assertEqual(WatchlistItem.objects.filter(user=self.user, title__in=[a, b]).count(), 2)
        self.assertEqual(self.save([a.id]).json()["saved"], [a.id])  # ikinci kez: zaten listede
        self.assertEqual(WatchlistItem.objects.filter(user=self.user, title=a).count(), 1)
        self.save([a.id], remove="1")
        self.assertFalse(WatchlistItem.objects.filter(user=self.user, title=a).exists())

    def test_watched_titles_are_not_saved(self):
        self.assertEqual(self.save([self.picks[0].id]).json()["saved"], [])
        self.assertFalse(WatchlistItem.objects.filter(user=self.user, title=self.picks[0]).exists())

    def test_guest_is_sent_to_login(self):
        self.client.logout()
        self.assertEqual(self.save([self.candidates[0].id]).status_code, 302)
        self.assertFalse(WatchlistItem.objects.filter(title=self.candidates[0]).exists())


class TwinPlacesTests(TestCase):
    def test_all_provinces_and_districts(self):
        names = [p[0] for p in twin.PROVINCES]
        self.assertEqual(len(names), 81)
        self.assertEqual(len(set(names)), 81)
        self.assertEqual(len(twin.PLACES), 973)
        self.assertEqual(len(set((il, ilce) for il, ilce, _, _ in twin.PLACES)), 973)

    def test_province_centres_are_in_turkey(self):
        turkey = Shapes(twin_geo.TURKEY)
        for name, lat, lon, _ in twin.PROVINCES:
            near = any(turkey.contains(lon + dx, lat + dy) for dx in (-0.1, 0, 0.1) for dy in (-0.1, 0, 0.1))
            self.assertTrue(near, name)

    def test_world_file(self):
        text = (Path(settings.BASE_DIR) / "core/static/core/twin-world.js").read_text(encoding="utf-8")
        data = json.loads(text.split("window.TWIN_WORLD = ", 1)[1].rstrip().rstrip(";"))
        self.assertEqual(data["n"], POINTS)
        self.assertEqual(len(base64.b64decode(data["land"])), (POINTS + 7) // 8)
        self.assertTrue(data["tr"])
        self.assertEqual(len(data["cities"]), 81)
