from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from .models import Comment, Favorite, ListItem, Review, ReviewLike, Title, TitleState, UserList, WatchlistItem

User = get_user_model()


class SmokeTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed", verbosity=0, stdout=open("nul" if __import__("os").name == "nt" else "/dev/null", "w"))
        cls.user = User.objects.create_user("tester", password="test-pass-123")
        cls.title = Title.objects.get(name="Yıldızlararası")

    def setUp(self):
        self.client.force_login(self.user)

    def test_public_pages_render(self):
        self.client.logout()
        lst = UserList.objects.first()
        review = Review.objects.exclude(text="").first()
        urls = [
            reverse("home"), reverse("films"), reverse("series"), reverse("browse") + "?sirala=puan&tur=bilim-kurgu",
            reverse("search") + "?q=şahsiyet", reverse("lists"), lst.get_absolute_url(), review.get_absolute_url(),
            self.title.get_absolute_url(), reverse("login"), reverse("signup"),
            reverse("profile", args=["mert"]),
        ] + [reverse("profile_tab", args=["mert", t]) for t in ["gunluk", "incelemeler", "izlediklerim", "izleme-listesi", "listeler"]]
        for url in urls:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)

    def test_logged_in_pages_render(self):
        for url in [reverse("home"), self.title.get_absolute_url(), reverse("settings"), reverse("list_create"),
                    reverse("profile", args=["tester"])]:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)

    def test_search_is_turkish_aware(self):
        r = self.client.get(reverse("search"), {"q": "ŞAHSİYET"})
        self.assertContains(r, "Şahsiyet")

    def test_rate_toggle_and_clear(self):
        url = reverse("rate", args=[self.title.slug])
        self.client.post(url, {"rating": 7}, HTTP_HX_REQUEST="true")
        state = TitleState.objects.get(user=self.user, title=self.title)
        self.assertEqual((state.rating, state.watched), (7, True))
        self.client.post(url, {"rating": 7})  # aynı puan tekrar -> kaldır
        state.refresh_from_db()
        self.assertIsNone(state.rating)

    def test_watchlist_favorite_watched_toggles(self):
        s = self.title.slug
        self.client.post(reverse("toggle_watchlist", args=[s]))
        self.assertTrue(WatchlistItem.objects.filter(user=self.user, title=self.title).exists())
        self.client.post(reverse("toggle_watched", args=[s]))  # izleyince izleme listesinden düşer
        self.assertFalse(WatchlistItem.objects.filter(user=self.user, title=self.title).exists())
        self.client.post(reverse("toggle_favorite", args=[s]))
        self.assertTrue(Favorite.objects.filter(user=self.user, title=self.title).exists())

    def test_review_like_comment_flow(self):
        self.client.post(reverse("review_create", args=[self.title.slug]),
                         {"watched_on": "2026-11-30", "rating": 9, "text": "Muhteşem.", "spoiler": "on"})
        review = Review.objects.get(user=self.user)
        self.assertTrue(review.spoiler)
        self.assertEqual(TitleState.objects.get(user=self.user, title=self.title).rating, 9)

        r = self.client.post(reverse("like_review", args=[review.pk]), HTTP_HX_REQUEST="true")
        self.assertContains(r, "pop")
        self.assertEqual(ReviewLike.objects.filter(review=review).count(), 1)

        self.client.post(review.get_absolute_url(), {"text": "Katılıyorum"})
        self.assertEqual(Comment.objects.filter(review=review).count(), 1)

        # Spoiler başkasına bulanık gösterilir
        self.client.force_login(User.objects.get(username="mert"))
        self.assertContains(self.client.get(review.get_absolute_url()), "show: false")

    def test_list_create_add_reorder(self):
        r = self.client.post(reverse("list_create"), {"name": "Favorilerimmmss", "description": "", "ranked": "on", "add": self.title.slug})
        lst = UserList.objects.get(user=self.user)
        self.assertRedirects(r, reverse("list_edit", args=[lst.pk]))
        other = Title.objects.get(name="Dark")
        self.client.post(reverse("list_add", args=[lst.pk]), {"title": other.slug, "next": "edit"})
        items = list(lst.items.all())
        self.assertEqual([i.title for i in items], [self.title, other])
        self.client.post(reverse("list_edit", args=[lst.pk]),
                         {"name": lst.name, "description": "", "ranked": "on", "order": [items[1].pk, items[0].pk]})
        self.assertEqual([i.title for i in lst.items.all()], [other, self.title])
        r = self.client.get(reverse("search"), {"q": "breaking", "liste": lst.pk}, HTTP_HX_REQUEST="true")
        self.assertContains(r, "Breaking Bad")

    def test_review_without_stars_uses_current_rating(self):
        self.client.post(reverse("rate", args=[self.title.slug]), {"rating": 9})
        self.client.post(reverse("review_create", args=[self.title.slug]), {"watched_on": "2026-12-01", "text": "Tekrar izledim"})
        self.assertEqual(Review.objects.get(user=self.user).rating, 9)

    def test_cannot_edit_others_list(self):
        lst = UserList.objects.exclude(user=self.user).first()
        self.assertEqual(self.client.get(reverse("list_edit", args=[lst.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse("list_add", args=[lst.pk]), {"title": self.title.slug}).status_code, 404)

    def test_signup(self):
        self.client.logout()
        r = self.client.post(reverse("signup"), {"username": "yeni", "email": "yeni@example.com",
                                                 "password1": "Gizli-sifre-42", "password2": "Gizli-sifre-42"})
        self.assertRedirects(r, reverse("signup_verify"))
        from django.core import mail
        code = mail.outbox[-1].subject.rsplit(" ", 1)[-1]
        r = self.client.post(reverse("signup_verify"), {"code": code})
        self.assertRedirects(r, reverse("home"))
        self.assertTrue(User.objects.get(username="yeni").profile)
