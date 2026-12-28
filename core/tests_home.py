from datetime import date, timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from . import activity
from .models import Comment, Favorite, Follow, Review, Title, TitleState, UserList

User = get_user_model()


class HomeTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user("izleyici", password="x-pass-123")
        cls.film = Title.objects.create(name="Uzun Film", kind=Title.FILM, runtime=150, poster_url="https://e.x/a.jpg", popularity=5)
        cls.film2 = Title.objects.create(name="Süresiz Film", kind=Title.FILM, poster_url="https://e.x/b.jpg", popularity=4)
        cls.series = Title.objects.create(name="Bir Dizi", kind=Title.SERIES, runtime=40, poster_url="https://e.x/c.jpg", popularity=3)

    def setUp(self):
        self.client.force_login(self.user)

    def test_activity_counts_films_episodes_and_minutes(self):
        today = date(2026, 12, 3)  # perşembe
        Review.objects.create(user=self.user, title=self.film, watched_on=today)
        Review.objects.create(user=self.user, title=self.series, watched_on=today, episodes=3)
        Review.objects.create(user=self.user, title=self.film2, watched_on=today - timedelta(days=1))
        Review.objects.create(user=self.user, title=self.film, watched_on=today - timedelta(days=400))  # aralık dışı
        a = activity.watch_activity(self.user, today=today)

        self.assertEqual(a["totals"], {"films": 2, "episodes": 1, "minutes": 150 + 120 + activity.FILM_MINUTES})
        self.assertEqual((a["active_days"], a["best_streak"]), (2, 2))
        self.assertTrue(a["estimated"])  # süresiz film tahminle sayıldı
        self.assertEqual(len(a["weeks"]), 53)
        self.assertTrue(all(len(w) == 7 for w in a["weeks"]))
        self.assertEqual(a["weeks"][0][0]["date"], "2025-12-01")  # ilk hafta pazartesiyle başlar
        day = a["weeks"][-1][3]
        self.assertTrue(day["today"])
        self.assertEqual((day["level"], day["text"]), (3, "1 film, 1 dizi · 270 dk"))
        self.assertTrue(a["weeks"][-1][4]["future"])
        self.assertEqual(a["this_week"]["episodes"], 1)
        self.assertEqual(a["top_weekday"], "Perşembe")

    def test_home_shows_calendar_and_quick_rating(self):
        Review.objects.create(user=self.user, title=self.series, watched_on=timezone.localdate(), episodes=2)
        TitleState.objects.create(user=self.user, title=self.film, watched=True)
        r = self.client.get(reverse("home"))
        self.assertContains(r, "izleme takvimin")
        self.assertContains(r, "1 dizi · 80 dk")
        self.assertContains(r, "İzledin ama puanlamadın")

        r = self.client.post(reverse("rate", args=[self.film.slug]), {"rating": 8, "from": "home"}, HTTP_HX_REQUEST="true")
        self.assertContains(r, "★★★★")
        self.assertEqual(TitleState.objects.get(user=self.user, title=self.film).rating, 8)

    def test_empty_calendar_and_guest_home(self):
        self.assertContains(self.client.get(reverse("home")), "Bugün ne izledin?")
        self.client.logout()
        r = self.client.get(reverse("home"))
        self.assertContains(r, "Günlüğünü başlat")
        self.assertNotContains(r, "izleme takvimin")

    def test_summary_wording(self):
        self.assertEqual(activity.summary(2, 0, 260), "2 film · 260 dk")
        self.assertEqual(activity.summary(0, 2, 90), "2 dizi · 90 dk")
        self.assertEqual(activity.summary(3, 5, 1450), "3 film, 5 dizi · 1.450 dk")

    def test_home_sections_and_order(self):
        Title.objects.filter(pk=self.film.pk).update(vote_count=900)
        Title.objects.filter(pk=self.series.pk).update(vote_count=500)
        TitleState.objects.create(user=self.user, title=self.film2, watched=True)
        UserList.objects.create(user=self.user, name="Favori filmlerim")
        r = self.client.get(reverse("home"))
        html = r.content.decode()
        order = ["İzledin ama puanlamadın", "Bu hafta en çok izlenen filmler",
                 "Bu hafta en çok izlenen diziler", "Tüm zamanların en çok izlenen filmleri",
                 "Tüm zamanların en çok izlenen dizileri", "Öne çıkan listeler", "izleme takvimin"]
        self.assertEqual([html.index(x) for x in order], sorted(html.index(x) for x in order))
        self.assertEqual([t.name for t in r.context["film_wall"]], ["Uzun Film", "Süresiz Film"])
        self.assertEqual([t.name for t in r.context["series_wall"]], ["Bir Dizi"])
        self.assertEqual([t.name for t in r.context["all_time_films"]], ["Uzun Film"])
        self.assertEqual([t.name for t in r.context["all_time_series"]], ["Bir Dizi"])

    def test_diary_entry_ignores_episode_count(self):
        # Bölüm sayısı artık sorulmuyor: gönderilse de yok sayılır
        self.client.post(reverse("review_create", args=[self.series.slug]), {"watched_on": "2026-12-01", "episodes": 4})
        self.client.post(reverse("review_create", args=[self.film.slug]), {"watched_on": "2026-12-01"})
        self.assertEqual(Review.objects.get(title=self.series).episodes, 1)
        self.assertEqual(Review.objects.get(title=self.film).episodes, 1)

    def test_friends_this_week(self):
        friend = User.objects.create_user("arkadas", password="x-pass-123")
        Follow.objects.create(follower=self.user, following=friend)
        Review.objects.create(user=friend, title=self.series, watched_on=timezone.localdate(), episodes=5, text="Harika", rating=8)
        Review.objects.create(user=friend, title=self.film, watched_on=timezone.localdate() - timedelta(days=1))
        Review.objects.create(user=friend, title=self.film, watched_on=timezone.localdate(), text="Sonu çok iyi", spoiler=True)
        Review.objects.create(user=friend, title=self.film2, watched_on=timezone.localdate() - timedelta(days=10), text="Eski")
        r = self.client.get(reverse("home"))
        self.assertContains(r, "Arkadaşların bu hafta")
        # Aynı filme ikinci yorum yeni izleme sayılmaz; 10 gün önceki kayıt bu haftaya girmez
        self.assertContains(r, "1 film · 1 dizi · 2 inceleme")
        [f] = r.context["friends"]
        self.assertEqual([it["title"].name for it in f["items"]], ["Uzun Film", "Bir Dizi"])
        self.assertContains(r, "“Harika”")
        self.assertContains(r, "★★★★")
        self.assertContains(r, "Spoiler içeren bir inceleme")
        self.assertNotContains(r, "Sonu çok iyi")
        self.assertNotContains(r, "Eski")
        self.assertContains(r, reverse("profile_tab", args=["arkadas", "gunluk"]))


class QuickWatchTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user("hizli", password="x-pass-123")
        cls.film = Title.objects.create(name="Hızlı Film", kind=Title.FILM, runtime=100)

    def setUp(self):
        self.client.force_login(self.user)
        self.toggle = reverse("toggle_watched", args=[self.film.slug])

    def entries(self):
        return Review.objects.filter(user=self.user, title=self.film)

    def test_watched_button_logs_today_and_undo_removes_it(self):
        self.client.post(self.toggle)
        r = self.entries().get()
        self.assertEqual((r.watched_on, r.quick, r.text), (timezone.localdate(), True, ""))
        self.assertEqual(activity.watch_activity(self.user)["totals"]["minutes"], 100)

        self.client.post(self.toggle)  # geri al
        self.assertFalse(self.entries().exists())

    def test_rating_marks_watched_and_fills_todays_entry(self):
        url = reverse("rate", args=[self.film.slug])
        self.client.post(url, {"rating": 6})
        self.assertEqual(self.entries().get().rating, 6)
        self.client.post(url, {"rating": 9})  # puanı değiştirmek yeni kayıt açmaz
        self.assertEqual(self.entries().get().rating, 9)

    def test_full_diary_entry_replaces_same_day_quick_entry(self):
        self.client.post(self.toggle)
        self.client.post(reverse("review_create", args=[self.film.slug]),
                         {"watched_on": timezone.localdate().isoformat(), "text": "Çok iyiydi"})
        r = self.entries().get()
        self.assertEqual((r.text, r.quick), ("Çok iyiydi", False))
        self.client.post(self.toggle)  # İzledim geri alınsa da elle yazılan kayıt kalır
        self.assertTrue(self.entries().exists())

    def test_rewatch_entry_keeps_quick_entry(self):
        self.client.post(self.toggle)
        self.client.post(reverse("review_create", args=[self.film.slug]), {"watched_on": "2026-11-01", "rewatch": "on"})
        self.assertEqual(self.entries().count(), 2)

    def test_manual_entry_same_day_prevents_duplicate(self):
        Review.objects.create(user=self.user, title=self.film, watched_on=timezone.localdate())
        self.client.post(self.toggle)
        self.assertEqual(self.entries().count(), 1)


class SeriesRuntimeParseTests(TestCase):
    def test_series_runtime_is_episode_length(self):
        from . import tmdb
        base = {"name": "D", "first_air_date": "2020-01-01", "credits": {"cast": [], "crew": []}}
        self.assertEqual(tmdb.parse(Title.SERIES, {**base, "episode_run_time": [52]})["runtime"], 52)
        # Yeni dizilerde episode_run_time çoğu zaman boş gelir; son bölümün süresine düşer
        self.assertEqual(tmdb.parse(Title.SERIES, {**base, "episode_run_time": [], "last_episode_to_air": {"runtime": 38}})["runtime"], 38)
        self.assertIsNone(tmdb.parse(Title.SERIES, base)["runtime"])


class WatchStateTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user("secici", password="x-pass-123")
        cls.film = Title.objects.create(name="Seçim Filmi", kind=Title.FILM, poster_url="https://e.x/s.jpg", popularity=9)
        cls.other = Title.objects.create(name="Başka Film", kind=Title.FILM, poster_url="https://e.x/o.jpg", popularity=8)

    def setUp(self):
        self.client.force_login(self.user)
        s = self.film.slug
        self.watched_url, self.list_url = reverse("toggle_watched", args=[s]), reverse("toggle_watchlist", args=[s])

    def state(self):
        st = TitleState.objects.filter(user=self.user, title=self.film).first()
        from .models import WatchlistItem
        return (bool(st and st.watched), WatchlistItem.objects.filter(user=self.user, title=self.film).exists())

    def test_watchlist_removes_plain_watched_without_asking(self):
        self.client.post(self.watched_url)
        self.assertEqual(self.state(), (True, False))
        r = self.client.post(self.list_url)
        self.assertEqual(self.state(), (False, True))
        self.assertFalse(Review.objects.filter(user=self.user, title=self.film).exists())
        self.assertContains(r, "Listemde")
        self.assertContains(r, "İzledim mi?")
        self.assertNotContains(r, "<dialog")

    def test_rated_title_asks_before_watchlist(self):
        self.client.post(reverse("rate", args=[self.film.slug]), {"rating": 8})
        page = self.client.get(self.film.get_absolute_url())
        self.assertContains(page, "İzleyeceğim'e alınsın mı?")
        self.assertContains(page, "puanın var. İzleyeceğim'e alırsan bu silinecek.")
        self.assertNotContains(page, "{#")  # şablon açıklaması sayfaya sızmasın
        r = self.client.post(self.list_url)  # onaysız istek hiçbir şeyi değiştirmez
        self.assertEqual(self.state(), (True, False))
        self.assertEqual(TitleState.objects.get(user=self.user, title=self.film).rating, 8)
        self.assertContains(r, "showModal()")
        r = self.client.post(self.list_url, {"confirm": "1"})
        self.assertEqual(self.state(), (False, True))
        self.assertIsNone(TitleState.objects.get(user=self.user, title=self.film).rating)
        self.assertFalse(Review.objects.filter(user=self.user, title=self.film).exists())
        self.assertContains(r, "Listemde")

    def test_confirmed_watchlist_deletes_rating_and_review(self):
        self.client.post(reverse("rate", args=[self.film.slug]), {"rating": 9})
        Review.objects.create(user=self.user, title=self.film, watched_on=date(2026, 1, 5), rating=9, text="Çok iyiydi")
        Review.objects.create(user=self.user, title=self.film, watched_on=date(2026, 2, 5), rewatch=True)
        page = self.client.get(self.film.get_absolute_url())
        self.assertContains(page, "puanın, 1 yorumun ve 1 günlük kaydın var. İzleyeceğim'e alırsan bunlar silinecek.")
        self.client.post(self.list_url, {"confirm": "1"})
        self.assertEqual(self.state(), (False, True))
        self.assertFalse(Review.objects.filter(user=self.user, title=self.film).exists())
        profile = self.client.get(reverse("profile", args=[self.user.username]))
        self.assertNotContains(profile, "Çok iyiydi")

    def test_review_left_after_unwatch_still_asks(self):
        Review.objects.create(user=self.user, title=self.film, watched_on=date(2026, 1, 5), text="Notlarım")
        TitleState.objects.create(user=self.user, title=self.film, watched=False)
        self.client.post(self.list_url)
        self.assertEqual(self.state(), (False, False))
        self.assertTrue(Review.objects.filter(user=self.user, title=self.film).exists())

    def test_unwatch_plain_watched_without_asking(self):
        self.client.post(self.watched_url)
        r = self.client.post(self.watched_url)
        self.assertEqual(self.state(), (False, False))
        self.assertFalse(Review.objects.filter(user=self.user, title=self.film).exists())
        self.assertNotContains(r, "<dialog")

    def test_unwatch_asks_when_only_review_exists(self):
        self.client.post(self.watched_url)
        Review.objects.create(user=self.user, title=self.film, watched_on=date(2026, 1, 5), text="Notlarım")
        page = self.client.get(self.film.get_absolute_url())
        self.assertContains(page, "İzledim işareti kaldırılsın mı?")
        self.assertContains(page, "1 yorumun var. İzledim işaretini kaldırırsan bu silinecek.")
        r = self.client.post(self.watched_url)
        self.assertEqual(self.state(), (True, False))
        self.assertContains(r, 'x-ref="askUnwatch" x-init')
        self.client.post(self.watched_url, {"confirm": "1"})
        self.assertEqual(self.state(), (False, False))
        self.assertFalse(Review.objects.filter(user=self.user, title=self.film).exists())

    def test_unwatch_with_rating_and_review_says_bunlar(self):
        self.client.post(reverse("rate", args=[self.film.slug]), {"rating": 7})
        Review.objects.create(user=self.user, title=self.film, watched_on=date(2026, 1, 5), text="Notlarım")
        page = self.client.get(self.film.get_absolute_url())
        self.assertContains(page, "puanın ve 1 yorumun var. İzledim işaretini kaldırırsan bunlar silinecek.")
        self.client.post(self.watched_url, {"confirm": "1"})
        self.assertIsNone(TitleState.objects.get(user=self.user, title=self.film).rating)

    def test_removing_from_watchlist_never_asks(self):
        self.client.post(self.list_url)
        r = self.client.post(self.list_url)
        self.assertEqual(self.state(), (False, False))
        self.assertNotContains(r, "<dialog")

    def test_watched_removes_watchlist(self):
        self.client.post(self.list_url)
        self.assertEqual(self.state(), (False, True))
        self.client.post(self.watched_url)
        self.assertEqual(self.state(), (True, False))

    def test_watched_posters_are_dimmed_for_viewer_only(self):
        TitleState.objects.create(user=self.user, title=self.film, watched=True)
        html = self.client.get(reverse("films")).content.decode()
        self.assertEqual(html.count("poster-watched"), 1)
        self.assertIn("İzledin", html)
        self.client.logout()
        self.assertNotContains(self.client.get(reverse("films")), "poster-watched")
        # yapımın kendi sayfasındaki büyük afiş soluklaşmaz
        self.client.force_login(self.user)
        self.assertNotContains(self.client.get(self.film.get_absolute_url()), "poster-watched")


class PersonPageTests(TestCase):
    """Kişiler TMDB kimliğiyle ayrılır: aynı adı taşıyan iki kişinin yapımları karışmaz."""

    @classmethod
    def setUpTestData(cls):
        from . import tmdb
        cls.horror = Title.objects.create(name="Çocuk Oyunu", kind=Title.FILM, year=1988, director="Tom Holland", popularity=5)
        cls.spider = Title.objects.create(name="Örümcek-Adam", kind=Title.FILM, year=2026, cast="Tom Holland, Zendaya", popularity=50)
        cls.series = Title.objects.create(name="Bir Dizi", kind=Title.SERIES, year=2010, director="Joel Coen, Tom Holland", popularity=3)
        tmdb.save_credits(cls.horror, [(1001, "Tom Holland", "director", 0)])
        tmdb.save_credits(cls.series, [(7, "Joel Coen", "creator", 0), (1001, "Tom Holland", "creator", 1)])
        tmdb.save_credits(cls.spider, [(2002, "Tom Holland", "cast", 0), (3003, "Zendaya", "cast", 1)])

    def test_same_name_people_are_kept_apart(self):
        r = self.client.get(reverse("person_detail", args=[1001]))
        self.assertEqual([t.name for t in r.context["directed"]], ["Bir Dizi", "Çocuk Oyunu"])
        self.assertEqual(r.context["acted"], [])
        self.assertContains(r, "Yönetmen · Dizi yaratıcısı")
        self.assertContains(r, "Aynı adı taşıyan başka kişiler de var")

        r = self.client.get(reverse("person_detail", args=[2002]))
        self.assertEqual([t.name for t in r.context["acted"]], ["Örümcek-Adam"])
        self.assertEqual(r.context["directed"], [])

    def test_name_lookup_picks_or_redirects(self):
        r = self.client.get(reverse("person"), {"ad": "Tom Holland"})
        self.assertEqual(len(r.context["people"]), 2)  # iki farklı kişi: seçtirir
        self.assertRedirects(self.client.get(reverse("person"), {"ad": "Zendaya"}), reverse("person_detail", args=[3003]))
        r = self.client.get(reverse("person"), {"ad": "Kimse Yok"})
        self.assertRedirects(r, reverse("search") + "?q=Kimse+Yok")
        self.assertEqual(self.client.get(reverse("person_detail", args=[9])).status_code, 404)

    def test_title_page_links_people_by_id(self):
        r = self.client.get(self.series.get_absolute_url())
        self.assertContains(r, 'href="/kisi/7/"')
        self.assertContains(r, 'href="/kisi/1001/"')
        r = self.client.get(self.spider.get_absolute_url())
        self.assertContains(r, 'href="/kisi/2002/"')
        self.assertNotContains(r, 'href="/kisi/1001/"')

    def test_credits_are_rewritten_on_refresh(self):
        from . import tmdb
        from .models import Credit
        tmdb.save_credits(self.horror, [(1001, "Tom Holland", "director", 0), (1001, "Tom Holland", "director", 0)])
        self.assertEqual(Credit.objects.filter(title=self.horror).count(), 1)


class DoubleSubmitTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user("cift", password="x-pass-123")
        cls.film = Title.objects.create(name="Çift Film", kind=Title.FILM)

    def setUp(self):
        self.client.force_login(self.user)
        self.url = reverse("review_create", args=[self.film.slug])
        self.data = {"watched_on": timezone.localdate().isoformat(), "rating": 6, "text": "Güzeldi", "spoiler": "on"}

    def test_same_review_sent_twice_is_saved_once(self):
        self.client.post(self.url, self.data)
        r = self.client.post(self.url, self.data)
        self.assertRedirects(r, self.film.get_absolute_url(), fetch_redirect_response=False)
        self.assertEqual(Review.objects.filter(user=self.user, title=self.film).count(), 1)

    def test_different_text_or_later_is_a_new_entry(self):
        self.client.post(self.url, self.data)
        self.client.post(self.url, {**self.data, "text": "Başka bir not"})
        self.assertEqual(Review.objects.filter(user=self.user, title=self.film).count(), 2)
        Review.objects.update(created_at=timezone.now() - timedelta(minutes=5))
        self.client.post(self.url, self.data)
        self.assertEqual(Review.objects.filter(user=self.user, title=self.film).count(), 3)

    def test_same_comment_sent_twice_is_saved_once(self):
        review = Review.objects.create(user=self.user, title=self.film, watched_on=date(2026, 1, 5), text="İnceleme")
        url = reverse("review_detail", args=[review.pk])
        self.client.post(url, {"text": "Katılıyorum"})
        self.client.post(url, {"text": "Katılıyorum"})
        self.assertEqual(review.comments.count(), 1)

    def test_pages_carry_double_submit_guard(self):
        self.assertContains(self.client.get(self.film.get_absolute_url()), "f.dataset.sent")


class OneRatingTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user("tekpuan", password="x-pass-123")
        cls.film = Title.objects.create(name="Tek Puan Filmi", kind=Title.FILM)
        cls.other = Title.objects.create(name="Öteki Film", kind=Title.FILM)

    def setUp(self):
        self.client.force_login(self.user)
        self.url = reverse("review_create", args=[self.film.slug])

    def post(self, text, rating=None, rewatch=False):
        data = {"watched_on": timezone.localdate().isoformat(), "text": text}
        if rating:
            data["rating"] = rating
        if rewatch:
            data["rewatch"] = "on"
        self.client.post(self.url, data)

    def ratings(self):
        return sorted(set(Review.objects.filter(user=self.user, title=self.film).values_list("rating", flat=True)))

    def test_new_rating_updates_older_entries(self):
        self.post("ilk", 6)
        self.post("ikinci", 2)
        self.assertEqual(self.ratings(), [2])
        self.assertEqual(TitleState.objects.get(user=self.user, title=self.film).rating, 2)

    def test_entry_without_stars_keeps_film_rating(self):
        self.post("ilk", 8)
        self.post("yıldızsız")
        self.assertEqual(self.ratings(), [8])

    def by_text(self):
        return dict(Review.objects.filter(user=self.user, title=self.film).values_list("text", "rating"))

    def test_rewatch_rating_leaves_first_viewing_alone(self):
        self.post("ilk", 8)
        self.post("ilk ek yorum")
        self.post("tekrar", 4, rewatch=True)
        self.post("tekrardan sonra yorum", 6)
        self.assertEqual(self.by_text(), {"ilk": 8, "ilk ek yorum": 8, "tekrar": 6, "tekrardan sonra yorum": 6})
        self.assertEqual(TitleState.objects.get(user=self.user, title=self.film).rating, 6)

    def test_rewatch_without_stars_starts_from_current_rating(self):
        self.post("ilk", 8)
        self.post("tekrar", rewatch=True)
        self.assertEqual(self.by_text(), {"ilk": 8, "tekrar": 8})

    def test_star_rating_changes_current_viewing_only(self):
        self.post("ilk", 8)
        self.post("tekrar", 8, rewatch=True)
        self.client.post(reverse("rate", args=[self.film.slug]), {"rating": 4})
        self.assertEqual(self.by_text(), {"ilk": 8, "tekrar": 4})

    def test_editing_first_viewing_does_not_touch_rewatch(self):
        self.post("ilk", 8)
        self.post("ilk ek", 8)
        self.post("tekrar", 6, rewatch=True)
        r = Review.objects.get(user=self.user, title=self.film, text="ilk")
        self.client.post(reverse("review_edit", args=[r.pk]),
                         {"watched_on": r.watched_on.isoformat(), "rating": 10, "text": r.text})
        self.assertEqual(self.by_text(), {"ilk": 10, "ilk ek": 10, "tekrar": 6})
        self.assertEqual(TitleState.objects.get(user=self.user, title=self.film).rating, 6)

    def test_rewatch_badge_in_recent(self):
        self.post("ilk", 8)
        self.post("tekrar", 6, rewatch=True)
        html = self.client.get(reverse("profile", args=[self.user.username])).content.decode()
        start = html.index("Son izledikleri")
        section = html[start:html.index("</section>", start)]
        self.assertEqual(section.count("Tekrar 1"), 1)

    def test_diary_has_one_row_per_viewing(self):
        self.post("ilk", 8)
        self.post("ilk ek yorum")
        self.post("")  # metinsiz ek kayıt
        self.post("tekrar", 6, rewatch=True)
        self.post("tekrardan sonra yorum")
        show = Title.objects.create(name="Diyar Dizisi", kind=Title.SERIES, runtime=40)
        for text in ("1. bölüm", ""):
            self.client.post(reverse("review_create", args=[show.slug]),
                             {"watched_on": timezone.localdate().isoformat(), "text": text, "episodes": 1})
        rows = list(self.client.get(reverse("profile_tab", args=[self.user.username, "gunluk"])).context["page"])
        film_rows = [(r.rewatch_no, r.rating, r.review_count) for r in rows if r.title == self.film]
        self.assertEqual(sorted(film_rows, key=str), sorted([(None, 8, 2), (1, 6, 2)], key=str))
        self.assertEqual(sorted(r.review_count for r in rows if r.title == show), [0, 1])

    def test_rewatches_are_numbered(self):
        self.post("ilk", 8)
        self.post("ikinci izleyiş", 6, rewatch=True)
        self.post("ara yorum")
        self.post("üçüncü izleyiş", 4, rewatch=True)
        recent = self.client.get(reverse("profile", args=[self.user.username])).context["recent"]
        self.assertEqual([(r.text, r.rewatch_no) for r in recent],
                         [("üçüncü izleyiş", 2), ("ikinci izleyiş", 1), ("ilk", None)])
        html = self.client.get(reverse("profile", args=[self.user.username])).content.decode()
        self.assertIn("Tekrar 2", html)
        r = Review.objects.get(text="üçüncü izleyiş")
        self.assertEqual(r.rewatch_no, 2)  # tek kayıtta da doğru
        self.assertContains(self.client.get(r.get_absolute_url()), "Tekrar 2")

    def recent(self):
        return list(self.client.get(reverse("profile", args=[self.user.username])).context["recent"])

    def test_extra_reviews_do_not_pile_up_in_recent(self):
        self.post("ilk", 6)
        self.post("ikinci yorum")
        self.post("üçüncü yorum")
        Review.objects.create(user=self.user, title=self.other, watched_on=timezone.localdate())
        recent = self.recent()
        self.assertEqual([r.title for r in recent], [self.other, self.film])
        self.assertEqual(recent[1].text, "ilk")  # film, izlendiği ilk kayıtla durur

    def test_rewatch_shows_again_in_recent(self):
        self.post("ilk", 6)
        self.post("ek yorum")
        self.post("yeniden izledim", rewatch=True)
        recent = self.recent()
        self.assertEqual([r.text for r in recent], ["yeniden izledim", "ilk"])

    def test_series_shows_once_with_latest_entry(self):
        show = Title.objects.create(name="Bir Dizi", kind=Title.SERIES, runtime=40)
        url = reverse("review_create", args=[show.slug])
        for text in ("1. bölüm", "2. bölüm"):
            self.client.post(url, {"watched_on": timezone.localdate().isoformat(), "text": text, "episodes": 1})
        self.assertEqual([r.text for r in self.recent()], ["2. bölüm"])

    def test_extra_review_does_not_add_minutes_to_calendar(self):
        self.film.runtime = 100
        self.film.save()
        self.post("ilk", 6)
        self.post("ek yorum")
        self.assertEqual(activity.watch_activity(self.user)["totals"]["films"], 1)
        self.post("yeniden", rewatch=True)
        a = activity.watch_activity(self.user)
        self.assertEqual((a["totals"]["films"], a["totals"]["minutes"]), (2, 200))


class DeleteChoicesTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user("silici", password="x-pass-123")
        cls.friend = User.objects.create_user("yanitci", password="x-pass-123")
        cls.film = Title.objects.create(name="Silme Filmi", kind=Title.FILM)

    def setUp(self):
        self.client.force_login(self.user)
        today = timezone.localdate()
        mk = lambda **kw: Review.objects.create(user=self.user, title=self.film, watched_on=today, **kw)
        self.first = mk(rating=6, text="ilk izleyiş yorumu")
        self.extra = mk(rating=6, text="ek yorum")
        self.rewatch = mk(rating=10, text="tekrar yorumu", rewatch=True)
        self.after = mk(rating=10, text="tekrardan sonra")
        TitleState.objects.create(user=self.user, title=self.film, watched=True, rating=10)
        from .models import Comment
        Comment.objects.create(user=self.friend, review=self.rewatch, text="katılıyorum")

    def texts(self):
        return sorted(Review.objects.filter(user=self.user, title=self.film).values_list("text", flat=True))

    def test_page_offers_both_choices_with_clear_wording(self):
        html = self.client.get(self.rewatch.get_absolute_url()).content.decode()
        self.assertIn("Yorumunu sil", html)
        self.assertIn("İzlemeyi sil", html)
        self.assertIn("1. tekrar izlemen", html)
        self.assertIn("bu izlemeye yazdığın 2 yorum da silinecek", html)
        self.assertIn("ona gelen 1 yanıt", html)
        self.assertIn("Yanıtlar", html)

    def test_clear_keeps_the_viewing(self):
        self.client.post(reverse("review_clear", args=[self.rewatch.pk]))
        self.rewatch.refresh_from_db()
        self.assertEqual((self.rewatch.text, self.rewatch.rating, self.rewatch.rewatch), ("", 10, True))
        self.assertEqual(self.rewatch.comments.count(), 0)
        recent = self.client.get(reverse("profile", args=[self.user.username])).context["recent"]
        self.assertIn(self.rewatch.pk, [r.pk for r in recent])
        self.assertTrue(TitleState.objects.get(user=self.user, title=self.film).watched)

    def test_clear_on_extra_review_removes_only_it(self):
        html = self.client.get(self.extra.get_absolute_url()).content.decode()
        self.assertIn("Yorumunu sil", html)
        self.assertNotIn("İzlemeyi sil", html)
        self.client.post(reverse("review_clear", args=[self.extra.pk]))
        self.assertEqual(self.texts(), ["ilk izleyiş yorumu", "tekrar yorumu", "tekrardan sonra"])

    def test_drop_rewatch_removes_that_viewing_only(self):
        self.client.post(reverse("review_delete", args=[self.rewatch.pk]))
        self.assertEqual(self.texts(), ["ek yorum", "ilk izleyiş yorumu"])
        st = TitleState.objects.get(user=self.user, title=self.film)
        self.assertEqual((st.watched, st.rating), (True, 6))

    def test_drop_first_viewing_keeps_rewatch(self):
        self.client.post(reverse("review_delete", args=[self.first.pk]))
        self.assertEqual(self.texts(), ["tekrar yorumu", "tekrardan sonra"])


class ShareImageTests(TestCase):
    def test_tag_points_to_own_domain(self):
        from django.template import Context, Template
        from django.test import RequestFactory
        req = RequestFactory().get("/", HTTP_HOST="localhost")
        html = Template("{% load fivie %}{% og_image url=u %}").render(
            Context({"request": req, "u": "https://image.tmdb.org/t/p/w780/abcde123.jpg"}))
        self.assertIn('content="http://localhost/paylas/w780/abcde123.jpg"', html)

    def test_rejects_other_paths(self):
        for url in ("/paylas/original/abcde123.jpg", "/paylas/w780/..%2Fsettings.jpg", "/paylas/w780/abcde123.png"):
            self.assertEqual(self.client.get(url).status_code, 404, url)


class NotFoundTests(TestCase):
    def setUp(self):
        Title.objects.create(name="Breaking Bad", year=2008, kind=Title.SERIES, slug="breaking-bad-2008")
        Title.objects.create(name="Blade Runner 2049", year=2017, slug="blade-runner-2049-2017")
        Title.objects.create(name="Blade Runner", year=1982, slug="blade-runner-1982")

    def test_wrong_year_redirects(self):
        self.assertRedirects(self.client.get("/y/breaking-bad-2007/"), "/y/breaking-bad-2008/", fetch_redirect_response=False)
        self.assertRedirects(self.client.get("/y/breaking-bad/"), "/y/breaking-bad-2008/", fetch_redirect_response=False)
        self.assertRedirects(self.client.get("/y/blade-runner-2049-2016/"), "/y/blade-runner-2049-2017/", fetch_redirect_response=False)
        self.assertRedirects(self.client.get("/y/blade-runner-1980/"), "/y/blade-runner-1982/", fetch_redirect_response=False)

    def test_unknown_page_is_fivie_404(self):
        with self.settings(DEBUG=False):
            r = self.client.get("/y/hic-olmayan-dizi-2001/")
        self.assertEqual(r.status_code, 404)
        self.assertContains(r, "Bu sayfa fivie'de yok", status_code=404)
        self.assertContains(r, 'value="hic olmayan dizi"', status_code=404)


class InputValidationTests(TestCase):
    def setUp(self):
        from django.core.cache import cache
        cache.clear()
        self.user = User.objects.create_user("dogrulama", password="x-pass-123")
        self.client.force_login(self.user)
        self.film = Title.objects.create(name="Deneme Filmi", year=2020, slug="deneme-filmi-2020")

    def test_list_order_ignores_bad_values(self):
        from .models import ListItem
        lst = UserList.objects.create(user=self.user, name="L")
        a = ListItem.objects.create(list=lst, title=self.film, position=0)
        other = Title.objects.create(name="Öteki", year=2021, slug="oteki-2021")
        b = ListItem.objects.create(list=lst, title=other, position=1)
        foreign = ListItem.objects.create(list=UserList.objects.create(user=User.objects.create_user("baska"), name="X"),
                                          title=self.film, position=5)
        r = self.client.post(reverse("list_edit", args=[lst.pk]),
                             {"name": "L", "order": ["abc", str(b.pk), "-1", str(foreign.pk), str(b.pk), str(a.pk)]})
        self.assertEqual(r.status_code, 302)
        a.refresh_from_db(); b.refresh_from_db(); foreign.refresh_from_db()
        self.assertEqual((b.position, a.position, foreign.position), (0, 1, 5))

    def post_review(self, **extra):
        data = {"watched_on": timezone.localdate().isoformat(), "episodes": 1, "rating": 8, "text": "iyi"}
        data.update(extra)
        return self.client.post(reverse("review_create", args=[self.film.slug]), data)

    def test_review_length_limit(self):
        self.post_review(text="a" * 5001)
        self.assertFalse(Review.objects.exists())
        self.post_review(text="a" * 5000)
        self.assertEqual(Review.objects.count(), 1)

    def test_watch_date_not_in_future(self):
        self.post_review(watched_on=(timezone.localdate() + timedelta(days=5)).isoformat())
        self.post_review(watched_on="1500-01-01")
        self.assertFalse(Review.objects.exists())

    def test_search_query_is_capped(self):
        r = self.client.get(reverse("search"), {"q": "x" * 5000})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.context["q"], "x" * 100)


class RateLimitTests(TestCase):
    def setUp(self):
        from django.core.cache import cache
        cache.clear()
        User.objects.create_user("hedef", password="dogru-sifre-91")

    def login(self, password, username="hedef"):
        return self.client.post(reverse("login"), {"username": username, "password": password})

    def test_login_locks_after_ten_wrong_passwords(self):
        for _ in range(10):
            self.assertEqual(self.login("yanlis").status_code, 200)
        r = self.login("dogru-sifre-91")
        self.assertEqual(r.status_code, 429)
        self.assertContains(r, "Çok fazla hatalı deneme", status_code=429)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_correct_login_still_works(self):
        self.login("yanlis")
        self.assertEqual(self.login("dogru-sifre-91").status_code, 302)

    def test_signup_limit_per_connection(self):
        from django.core import mail
        for i in range(5):
            r = self.client.post(reverse("signup"), {"username": f"yeni{i}", "email": f"yeni{i}@example.com", "password1": "Uzun-Sifre-8812", "password2": "Uzun-Sifre-8812"})
            self.assertEqual(r.status_code, 302, r.content[:300])
            r = self.client.post(reverse("signup_verify"), {"code": mail.outbox[-1].subject.rsplit(" ", 1)[-1]})
            self.assertEqual(r.status_code, 302)
            self.client.logout()
        r = self.client.post(reverse("signup"), {"username": "yeni9", "email": "yeni9@example.com", "password1": "Uzun-Sifre-8812", "password2": "Uzun-Sifre-8812"})
        self.assertEqual(r.status_code, 429)
        self.assertFalse(User.objects.filter(username="yeni9").exists())

    def test_tmdb_import_limit(self):
        from unittest import mock
        from . import tmdb, views
        made = []

        def fake_import(kind, tmdb_id):
            t = Title.objects.create(name=f"T{tmdb_id}", kind=kind, tmdb_id=tmdb_id, year=2000)
            made.append(t)
            return t
        with mock.patch.object(tmdb, "enabled", return_value=True), mock.patch.object(tmdb, "import_title", side_effect=fake_import):
            for i in range(views.TMDB_IMPORT_LIMIT + 3):
                self.client.get(reverse("tmdb_open", args=["film", 1000 + i]))
        self.assertEqual(len(made), views.TMDB_IMPORT_LIMIT)

    def test_client_ip_uses_tunnel_value(self):
        from django.test import RequestFactory, override_settings
        from .throttle import client_ip
        req = RequestFactory().get("/", HTTP_X_FORWARDED_FOR="6.6.6.6, 1.2.3.4", REMOTE_ADDR="127.0.0.1")
        with override_settings(BEHIND_PROXY=True):
            self.assertEqual(client_ip(req), "1.2.3.4")
        with override_settings(BEHIND_PROXY=False):
            self.assertEqual(client_ip(req), "127.0.0.1")


class LoginPageTests(TestCase):
    def test_login_inputs_styled_and_turkish_for_english_browser(self):
        r = self.client.get(reverse("login"), HTTP_ACCEPT_LANGUAGE="en-US,en;q=0.9")
        self.assertContains(r, "E-posta")
        self.assertContains(r, "Şifre")
        self.assertNotContains(r, "Username")
        html = r.content.decode()
        for name in ("username", "password"):
            tag = html[html.index(f'name="{name}"') - 300:html.index(f'name="{name}"') + 300]
            self.assertIn("rounded-xl", tag, name)

    def test_wrong_password_message_is_turkish(self):
        User.objects.create_user("biri", password="dogru-sifre-91")
        r = self.client.post(reverse("login"), {"username": "biri", "password": "yanlis"}, HTTP_ACCEPT_LANGUAGE="en")
        self.assertNotContains(r, "Please enter a correct")


class LiveSearchTriggerTests(TestCase):
    def test_header_search_skips_empty_and_cancels_stale(self):
        html = self.client.get(reverse("home")).content.decode()
        # htmx süzgeci tam olarak true dönmeli; metin dönerse istek hiç gitmez
        self.assertIn("""hx-trigger="input[this.value.trim() !== ''] changed delay:250ms, focus[this.value.trim() !== '']\"""", html)
        self.assertIn('hx-sync="this:replace"', html)


class DiaryDialogLookTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("gorunum", password="x-pass-123")
        self.client.force_login(self.user)
        self.film = Title.objects.create(name="Görünüm Filmi", year=2020, slug="gorunum-filmi-2020")

    def test_title_dialog_uses_calendar_and_toggles(self):
        html = self.client.get(self.film.get_absolute_url()).content.decode()
        today = timezone.localdate().isoformat()
        self.assertIn(f"fivieDatePicker('{today}', '{today}')", html)
        self.assertIn('<input type="hidden" name="watched_on"', html)
        self.assertNotIn('type="date"', html)
        self.assertEqual(html.count('<label class="chip'), 2)
        self.assertIn("dialog-purple", html)
        self.assertRegex(html, r"/static/core/fivie\.css\?v=\d+")

    def test_edit_page_keeps_saved_date(self):
        r = Review.objects.create(user=self.user, title=self.film, watched_on=date(2025, 3, 9))
        html = self.client.get(reverse("review_edit", args=[r.pk])).content.decode()
        self.assertIn("fivieDatePicker('2025-03-09'", html)
        self.client.post(reverse("review_edit", args=[r.pk]), {"watched_on": "2025-03-10", "text": "", "spoiler": "on"})
        r.refresh_from_db()
        self.assertEqual((r.watched_on, r.spoiler), (date(2025, 3, 10), True))


class RepliesAndMentionsTests(TestCase):
    def setUp(self):
        from .models import Comment
        self.Comment = Comment
        self.me = User.objects.create_user("ben", password="x-pass-123")
        self.author = User.objects.create_user("yazar", password="x-pass-123")
        self.author.profile.display_name = "Yazar Kişi"; self.author.profile.save()
        self.deniz = User.objects.create_user("deniz", password="x-pass-123")
        self.deneme = User.objects.create_user("deneme", password="x-pass-123")
        self.film = Title.objects.create(name="Yanıt Filmi", year=2020, slug="yanit-filmi-2020")
        self.review = Review.objects.create(user=self.author, title=self.film, text="İyiydi", watched_on=date(2026, 12, 1))
        self.client.force_login(self.me)

    def test_back_button_falls_back_to_title(self):
        r = self.client.get(self.review.get_absolute_url())
        self.assertContains(r, f'href="{self.film.get_absolute_url()}" x-data')
        self.assertContains(r, "Geri")

    def test_mention_suggestions_put_thread_first(self):
        self.Comment.objects.create(user=self.deneme, review=self.review, text="ilk")
        data = self.client.get(reverse("mention_search"), {"q": "de", "inceleme": self.review.pk}).json()["results"]
        self.assertEqual([p["username"] for p in data], ["deneme", "deniz"])
        self.assertTrue(data[0]["here"])
        # yalnız "@": sohbettekiler (inceleme sahibi önce)
        data = self.client.get(reverse("mention_search"), {"q": "", "inceleme": self.review.pk}).json()["results"]
        self.assertEqual([p["username"] for p in data], ["yazar", "deneme"])
        # görünen ada göre de bulur, kendini önermez
        data = self.client.get(reverse("mention_search"), {"q": "kiş"}).json()["results"]
        self.assertEqual([p["username"] for p in data], ["yazar"])
        self.assertEqual(self.client.get(reverse("mention_search"), {"q": "ben"}).json()["results"], [])

    def test_mention_search_needs_login(self):
        self.client.logout()
        self.assertEqual(self.client.get(reverse("mention_search"), {"q": "de"}).status_code, 302)

    def test_mentions_render_display_name_and_escape(self):
        from django.template import Context, Template
        t = Template("{% load fivie %}{{ s|mentions }}")
        html = t.render(Context({"s": "@yazar haklısın. @YOKBOYLE <b>x</b> mail@deneme.com @deneme."}))
        self.assertIn('<a href="/@yazar/" class="mention" title="@yazar">@Yazar Kişi</a> haklısın.', html)
        self.assertIn("@YOKBOYLE &lt;b&gt;x&lt;/b&gt;", html)
        self.assertIn("mail@deneme.com", html)  # e-posta etiket sayılmaz
        self.assertIn('title="@deneme">@deneme</a>.', html)

    def test_card_shows_first_two_replies(self):
        for i, u in enumerate([self.deneme, self.deniz, self.me]):
            self.Comment.objects.create(user=u, review=self.review, text=f"yanıt {i} @yazar")
        html = self.client.get(self.film.get_absolute_url()).content.decode()
        self.assertIn("yanıt 0", html)
        self.assertIn("yanıt 1", html)
        self.assertNotIn("yanıt 2", html)
        self.assertIn("1 yanıt daha göster", html)
        self.assertIn("@Yazar Kişi", html)

    def test_reply_box_has_mentions(self):
        html = self.client.get(self.review.get_absolute_url()).content.decode()
        self.assertIn(f"fivieMentions('{reverse('mention_search')}', {self.review.pk})", html)


class RewatchNeedsFirstWatchTests(TestCase):
    """Hiç izlenmemiş bir yapım "tekrar izledim" diye günlüğe girilemez."""

    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user("ilkkez", password="x-pass-123")
        cls.film = Title.objects.create(name="İlk Kez Filmi", kind=Title.FILM)

    def setUp(self):
        self.client.force_login(self.user)
        self.url = reverse("review_create", args=[self.film.slug])

    def test_first_entry_cannot_be_rewatch(self):
        self.client.post(self.url, {"watched_on": "2026-11-01", "rewatch": "on", "text": "Harika"})
        review = Review.objects.get(user=self.user, title=self.film)
        self.assertFalse(review.rewatch)

    def test_rewatch_allowed_after_first_watch(self):
        self.client.post(self.url, {"watched_on": "2026-10-01"})
        self.client.post(self.url, {"watched_on": "2026-11-01", "rewatch": "on"})
        self.assertEqual(list(Review.objects.filter(user=self.user, title=self.film).order_by("pk").values_list("rewatch", flat=True)),
                         [False, True])

    def test_dialog_shows_rewatch_closed_before_first_watch(self):
        html = self.client.get(self.film.get_absolute_url()).content.decode()
        self.assertIn("chip-off", html)
        self.assertIn("ilk kez ekledikten sonra", html)
        Review.objects.create(user=self.user, title=self.film, watched_on=date(2026, 10, 1))
        html = self.client.get(self.film.get_absolute_url()).content.decode()
        self.assertNotIn("chip-off", html)

    def test_editing_first_entry_cannot_make_it_rewatch(self):
        first = Review.objects.create(user=self.user, title=self.film, watched_on=date(2026, 10, 1), text="ilk")
        self.client.post(reverse("review_edit", args=[first.pk]), {"watched_on": "2026-10-01", "text": "ilk", "rewatch": "on"})
        first.refresh_from_db()
        self.assertFalse(first.rewatch)

    def test_deleting_first_watch_turns_next_rewatch_into_first(self):
        first = Review.objects.create(user=self.user, title=self.film, watched_on=date(2026, 10, 1))
        again = Review.objects.create(user=self.user, title=self.film, watched_on=date(2026, 11, 1), rewatch=True)
        TitleState.objects.create(user=self.user, title=self.film, watched=True)
        self.client.post(reverse("review_delete", args=[first.pk]))
        again.refresh_from_db()
        self.assertFalse(again.rewatch)


class LoginReturnsToPageTests(TestCase):
    """Giriş yapmadan bir işlem (günlüğe kaydet, beğen…) denenince girişten sonra 405 sayfasına değil, o sayfaya dönülür."""

    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user("donus", password="x-pass-123")
        cls.film = Title.objects.create(name="Dönüş Filmi", kind=Title.FILM)

    def test_logged_out_save_goes_to_login_with_title_page_as_next(self):
        page = self.film.get_absolute_url()
        r = self.client.post(reverse("review_create", args=[self.film.slug]), {"watched_on": "2026-11-01"},
                             HTTP_REFERER="http://testserver" + page)
        self.assertEqual(r.status_code, 302)
        self.assertIn("next=" + page.replace("/", "%2F"), r["Location"])
        self.assertNotIn("kaydet", r["Location"])

    def test_old_link_to_post_only_address_returns_to_its_page(self):
        save_url = reverse("review_create", args=[self.film.slug])
        r = self.client.post(reverse("login") + "?next=" + save_url, {"username": "donus", "password": "x-pass-123"})
        self.assertRedirects(r, self.film.get_absolute_url(), fetch_redirect_response=False)

    def test_normal_next_still_works(self):
        page = self.film.get_absolute_url()
        r = self.client.post(reverse("login") + "?next=" + page, {"username": "donus", "password": "x-pass-123"})
        self.assertRedirects(r, page, fetch_redirect_response=False)

    def test_htmx_action_redirects_whole_page(self):
        r = self.client.post(reverse("toggle_watched", args=[self.film.slug]), HTTP_HX_REQUEST="true",
                             HTTP_REFERER="http://testserver" + self.film.get_absolute_url())
        self.assertEqual(r.status_code, 204)
        self.assertTrue(r["HX-Redirect"].startswith(reverse("login")))

    def test_foreign_referer_is_ignored(self):
        r = self.client.post(reverse("review_create", args=[self.film.slug]), HTTP_REFERER="https://kotu.example/x")
        self.assertIn("next=%2F", r["Location"])
        self.assertNotIn("kotu", r["Location"])


class InlineRepliesTests(TestCase):
    """İnceleme kartında yanıtların hepsi ve yanıt kutusu sayfa değiştirmeden açılır."""
    HX = {"HTTP_HX_REQUEST": "true"}

    @classmethod
    def setUpTestData(cls):
        cls.author = User.objects.create_user("yazar", password="Uzun-Sifre-8812")
        cls.other = User.objects.create_user("okur", password="Uzun-Sifre-8812")
        film = Title.objects.create(name="Yanıtlı Film", kind=Title.FILM, poster_url="https://e.x/y.jpg", popularity=9)
        cls.review = Review.objects.create(user=cls.author, title=film, watched_on=timezone.localdate(), text="güzel")
        for i in range(4):
            Comment.objects.create(user=cls.other, review=cls.review, text=f"yanit-{i}")
        cls.url = reverse("review_replies", args=[cls.review.pk])

    def test_card_links_open_in_place(self):
        page = self.client.get(self.review.title.get_absolute_url()).content.decode()
        self.assertIn(f'hx-get="{self.url}"', page)
        self.assertIn('hx-target="next .reply-thread"', page)
        self.assertIn("2 yanıt daha göster", page)
        self.assertNotIn("yanit-3", page)  # kartta ilk ikisi

    def test_thread_shows_all_replies(self):
        r = self.client.get(self.url, **self.HX)
        for i in range(4):
            self.assertContains(r, f"yanit-{i}")
        self.assertContains(r, "Giriş yap</a> ve yanıt yaz")  # girişsiz: kutu yok
        self.assertNotContains(r, "<textarea")

    def test_without_htmx_goes_to_review_page(self):
        self.assertRedirects(self.client.get(self.url), self.review.get_absolute_url() + "#yorumlar",
                             fetch_redirect_response=False)

    def test_reply_is_added_in_place(self):
        self.client.force_login(self.other)
        r = self.client.get(self.url + "?yaz=1", **self.HX)
        self.assertContains(r, "<textarea")
        r = self.client.post(self.url, {"text": "yerinde yanit"}, **self.HX)
        self.assertContains(r, "yerinde yanit")
        self.assertContains(r, 'hx-swap-oob="innerHTML:.yanit-sayi-%d">5 yanıt' % self.review.pk)
        self.client.post(self.url, {"text": "yerinde yanit"}, **self.HX)  # çift tık: ikinci kez eklenmez
        self.assertEqual(self.review.comments.filter(text="yerinde yanit").count(), 1)

    def test_anonymous_post_redirects_to_login(self):
        r = self.client.post(self.url, {"text": "x"}, **self.HX)
        self.assertTrue(r["HX-Redirect"].startswith(reverse("login")))
        self.assertEqual(self.review.comments.count(), 4)

    def test_author_deletes_reply_in_place(self):
        self.client.force_login(self.author)
        c = self.review.comments.first()
        r = self.client.post(reverse("comment_delete", args=[c.pk]), **self.HX)
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(r, c.text)
        self.assertContains(r, "3 yanıt")


class FavoriteRatingTests(TestCase):
    """Profildeki favorilerin altında kişinin verdiği puan görünür."""

    def test_favorite_shows_owners_rating(self):
        person = User.objects.create_user("favci", password="Uzun-Sifre-8812")
        rated = Title.objects.create(name="Puanlı Favori", kind=Title.FILM, poster_url="https://e.x/f.jpg")
        unrated = Title.objects.create(name="Puansız Favori", kind=Title.FILM, poster_url="https://e.x/g.jpg")
        Favorite.objects.create(user=person, title=rated)
        Favorite.objects.create(user=person, title=unrated)
        TitleState.objects.create(user=person, title=rated, watched=True, rating=7)
        other = User.objects.create_user("baskasi", password="Uzun-Sifre-8812")
        TitleState.objects.create(user=other, title=unrated, watched=True, rating=2)  # başkasının puanı görünmez
        html = self.client.get(reverse("profile", args=[person.username])).content.decode()
        fav = html[html.index("Favorileri"):html.index("Son izledikleri")]
        self.assertEqual(fav.count('class="stars'), 1)
        self.assertIn("★★★½", fav)


class AnimePageTests(TestCase):
    """Animeler sayfası: anime işaretli diziler ve filmler; ?tip= ile ayrılır."""

    @classmethod
    def setUpTestData(cls):
        mk = lambda name, kind, anime: Title.objects.create(name=name, kind=kind, is_anime=anime, poster_url="https://e.x/a.jpg")
        mk("Anime Dizisi", Title.SERIES, True)
        mk("Anime Filmi", Title.FILM, True)
        mk("Normal Dizi", Title.SERIES, False)

    def names(self, url):
        return [t.name for t in self.client.get(url).context["page"]]

    def test_lists_only_anime(self):
        self.assertCountEqual(self.names(reverse("anime")), ["Anime Dizisi", "Anime Filmi"])

    def test_kind_filter(self):
        self.assertEqual(self.names(reverse("anime") + "?tip=dizi"), ["Anime Dizisi"])
        self.assertEqual(self.names(reverse("anime") + "?tip=film"), ["Anime Filmi"])
        self.assertCountEqual(self.names(reverse("anime") + "?tip=bilinmeyen"), ["Anime Dizisi", "Anime Filmi"])

    def test_anime_still_in_series(self):
        self.assertIn("Anime Dizisi", self.names(reverse("series")))

    def test_menu_link_after_series(self):
        html = self.client.get(reverse("home")).content.decode()
        self.assertLess(html.index(">Diziler<"), html.index(">Animeler<"))


class AnimeTabsTests(TestCase):
    def test_kind_tabs_shown_only_on_anime_page(self):
        self.assertContains(self.client.get(reverse("anime")), "Anime dizileri")
        self.assertNotContains(self.client.get(reverse("series")), "Anime dizileri")


class LegalPagesTests(TestCase):
    """Sitenin altındaki yasal metinler: koşullar, gizlilik, KVKK, çerezler."""
    PAGES = ["legal_terms", "legal_privacy", "legal_kvkk", "legal_cookies"]

    def test_pages_open_and_are_linked_from_footer(self):
        home = self.client.get(reverse("home")).content.decode()
        for name in self.PAGES:
            r = self.client.get(reverse(name))
            self.assertEqual(r.status_code, 200, name)
            self.assertIn(f'href="{reverse(name)}"', home, name)

    @override_settings(CONTACT_EMAIL="iletisim@example.com", DATA_CONTROLLER="Deneme Kişi")
    def test_kvkk_names_controller_and_contact(self):
        r = self.client.get(reverse("legal_kvkk"))
        self.assertContains(r, "<b>Deneme Kişi</b>")
        self.assertContains(r, "mailto:iletisim@example.com")
        self.assertNotContains(r, "eklenecek")

    @override_settings(CONTACT_EMAIL="")
    def test_missing_contact_is_visible(self):
        self.assertContains(self.client.get(reverse("legal_kvkk")), "[iletişim e-postası eklenecek]")

    def test_signup_mentions_terms_and_kvkk(self):
        r = self.client.get(reverse("signup"))
        self.assertContains(r, f'href="{reverse("legal_terms")}"')
        self.assertContains(r, f'href="{reverse("legal_kvkk")}"')


class BrowseInPlaceTests(TestCase):
    """Filmler/Diziler: tür ve sıralama değişince sayfa yenilenmez, yalnız liste kutusu gelir."""
    @classmethod
    def setUpTestData(cls):
        from .models import Genre
        cls.action = Genre.objects.create(name="Aksiyon", slug="aksiyon")
        cls.drama = Genre.objects.create(name="Dram", slug="dram")
        a = Title.objects.create(name="Patlamalı Film", kind=Title.FILM, popularity=5)
        a.genres.add(cls.action)
        d = Title.objects.create(name="Ağlatan Film", kind=Title.FILM, popularity=4)
        d.genres.add(cls.drama)

    def test_full_page_has_boosted_filters(self):
        r = self.client.get(reverse("films"))
        self.assertContains(r, "<html", html=False)
        self.assertContains(r, 'id="browse"')
        self.assertContains(r, 'hx-boost="true" class="genre-chips')

    def test_htmx_request_returns_only_the_list(self):
        r = self.client.get(reverse("films") + "?sirala=populer&tur=aksiyon", HTTP_HX_REQUEST="true", HTTP_HX_TARGET="browse")
        self.assertNotContains(r, "<html")
        self.assertContains(r, 'id="browse"')
        self.assertContains(r, "Patlamalı Film")
        self.assertNotContains(r, "Ağlatan Film")

    def test_poster_links_are_not_boosted(self):
        r = self.client.get(reverse("films"), HTTP_HX_REQUEST="true", HTTP_HX_TARGET="browse")
        html = r.content.decode()
        grid = html[html.index("browse-grid"):html.index('<div hx-boost="true" hx-swap="outerHTML show:#browse:top">')]
        self.assertIn("/y/patlamali-film/", grid)
        self.assertNotIn("hx-boost", grid)


class HeroOrbitTests(TestCase):
    def test_anonymous_home_has_poster_ring(self):
        for i in range(14):
            Title.objects.create(name=f"Afişli {i}", kind=Title.FILM, poster_url=f"https://e.x/{i}.jpg", popularity=100 - i)
        r = self.client.get(reverse("home"))
        self.assertContains(r, "data-orbit")
        self.assertContains(r, "core/orbit")  # betik yükleniyor
        self.assertContains(r, 'class="orbit-item"', count=12)
        self.assertContains(r, 'data-name="Afişli 0"')

    def test_logged_in_home_has_no_ring(self):
        from django.contrib.auth.models import User
        self.client.force_login(User.objects.create_user("halkasiz", None, "Uzun-Sifre-1"))
        r = self.client.get(reverse("home"))
        self.assertNotContains(r, "data-orbit")
        self.assertNotContains(r, "core/orbit")


class HeroDiaryTests(TestCase):
    def test_shows_recent_public_entries_and_respects_privacy(self):
        from django.contrib.auth.models import User
        from .models import Profile, Review
        open_user = User.objects.create_user("acik", None, "Uzun-Sifre-1")
        shy = User.objects.create_user("gizli", None, "Uzun-Sifre-2")
        Profile.objects.filter(user=shy).update(is_private=True)
        a = Title.objects.create(name="Açık Film", kind=Title.FILM, poster_url="https://e.x/a.jpg")
        b = Title.objects.create(name="Gizli Film", kind=Title.FILM, poster_url="https://e.x/b.jpg")
        Review.objects.create(user=open_user, title=a, rating=8, text="Uzun uzun anlatılacak kadar güzel bir filmdi.")
        hidden = Review.objects.create(user=shy, title=b, rating=6, text="Bunu kimse görmemeli, gizli profilim var.")
        r = self.client.get(reverse("home"))
        self.assertContains(r, "fivie'de son eklenenler")
        self.assertContains(r, "Uzun uzun anlatılacak")
        # afiş halkasında yapım adı geçebilir; gizli kişinin kaydı günlükte olmamalı
        self.assertNotContains(r, hidden.get_absolute_url())
        self.assertNotContains(r, "kimse görmemeli")
