"""Gizlilik ayarları ve profil fotoğrafı."""
import shutil
import tempfile
from io import BytesIO
from pathlib import Path

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from .models import Favorite, Follow, ListItem, Profile, Review, Title, TitleState, UserList, WatchlistItem


class PrivacyTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.film = Title.objects.create(name="Gizli Film", kind=Title.FILM, poster_url="https://e.x/a.jpg", popularity=5)
        cls.fav = Title.objects.create(name="Favori Film", kind=Title.FILM, poster_url="https://e.x/b.jpg", popularity=4)
        cls.later = Title.objects.create(name="Sonra Film", kind=Title.FILM, poster_url="https://e.x/c.jpg", popularity=3)
        cls.owner = User.objects.create_user("sahip", "sahip@example.com", "Uzun-Sifre-1")
        cls.friend = User.objects.create_user("dost", "dost@example.com", "Uzun-Sifre-2")  # sahibin takip ettiği
        cls.stranger = User.objects.create_user("yabanci", "yabanci@example.com", "Uzun-Sifre-3")
        Follow.objects.create(follower=cls.owner, following=cls.friend)
        Follow.objects.create(follower=cls.stranger, following=cls.owner)  # sahibi takip etmek yetmez
        Follow.objects.create(follower=cls.friend, following=cls.owner)
        today = timezone.localdate()
        cls.review = Review.objects.create(user=cls.owner, title=cls.film, text="çok gizli düşünceler", rating=8, watched_on=today)
        cls.quick = Review.objects.create(user=cls.owner, title=cls.fav, quick=True, rating=6, watched_on=today)
        TitleState.objects.create(user=cls.owner, title=cls.film, watched=True, rating=8)
        Favorite.objects.create(user=cls.owner, title=cls.fav)
        WatchlistItem.objects.create(user=cls.owner, title=cls.later)
        cls.lst = UserList.objects.create(user=cls.owner, name="Gizli liste")
        ListItem.objects.create(list=cls.lst, title=cls.film, position=1)

    def set_privacy(self, **values):
        Profile.objects.filter(user=self.owner).update(**values)

    def as_user(self, user):
        self.client.force_login(user) if user else self.client.logout()

    # ---- kural

    def test_hidden_for(self):
        p = Profile.objects.get(user=self.owner)
        self.assertEqual(p.hidden_for(self.stranger), set())
        p.reviews_visibility = Profile.FOLLOWING
        p.watchlist_visibility = Profile.ONLY_ME
        self.assertEqual(p.hidden_for(self.stranger), {"reviews", "watchlist"})
        self.assertEqual(p.hidden_for(self.friend), {"watchlist"})
        self.assertEqual(p.hidden_for(self.owner), set())
        p.is_private = True  # gizli profilde bölüm seçimleri yerine gizli profil seviyesi geçerli
        self.assertEqual(p.hidden_for(self.stranger), set(Profile.SECTIONS))
        self.assertEqual(p.hidden_for(self.friend), set())
        p.private_level = Profile.ONLY_ME
        self.assertEqual(p.hidden_for(self.friend), set(Profile.SECTIONS))
        self.assertEqual(p.hidden_for(self.owner), set())

    # ---- profil sayfası

    def test_public_by_default(self):
        self.as_user(None)
        r = self.client.get(reverse("profile", args=["sahip"]))
        self.assertContains(r, "çok gizli düşünceler")
        self.assertNotContains(r, "gizli tutuyor")

    def test_private_profile_hides_everything_from_strangers(self):
        self.set_privacy(is_private=True)
        for viewer in (None, self.stranger):
            self.as_user(viewer)
            r = self.client.get(reverse("profile", args=["sahip"]))
            self.assertContains(r, "🔒 Gizli profil")
            self.assertNotContains(r, "çok gizli düşünceler")
            self.assertNotContains(r, "Favori Film")
            self.assertContains(r, "gizli tutuyor")
            for tab in ("gunluk", "incelemeler", "izlediklerim", "izleme-listesi", "listeler"):
                r = self.client.get(reverse("profile_tab", args=["sahip", tab]))
                self.assertContains(r, "bu bölümü gizli tutuyor", msg_prefix=tab)
                self.assertNotContains(r, "Gizli Film", msg_prefix=tab)
                self.assertNotContains(r, "Sonra Film", msg_prefix=tab)

    def test_people_owner_follows_still_see(self):
        self.set_privacy(is_private=True, watchlist_visibility=Profile.ONLY_ME)  # bölüm seçimi gizli profilde geçersiz
        self.as_user(self.friend)
        r = self.client.get(reverse("profile", args=["sahip"]))
        self.assertContains(r, "çok gizli düşünceler")
        self.assertContains(r, "Favori Film")
        r = self.client.get(reverse("profile_tab", args=["sahip", "izleme-listesi"]))
        self.assertContains(r, "Sonra Film")

    def test_private_only_me_hides_from_everyone(self):
        self.set_privacy(is_private=True, private_level=Profile.ONLY_ME)
        self.as_user(self.friend)
        r = self.client.get(reverse("profile", args=["sahip"]))
        self.assertNotContains(r, "çok gizli düşünceler")
        self.assertNotContains(r, "Favori Film")
        self.assertNotContains(self.client.get(self.film.get_absolute_url()), "çok gizli düşünceler")
        self.assertEqual(self.client.get(reverse("list_detail", args=[self.lst.pk])).status_code, 404)
        self.as_user(self.owner)
        self.assertContains(self.client.get(reverse("profile", args=["sahip"])), "çok gizli düşünceler")

    def test_owner_always_sees_own_profile(self):
        self.set_privacy(is_private=True, **{f"{s}_visibility": Profile.ONLY_ME for s in Profile.SECTIONS})
        self.as_user(self.owner)
        r = self.client.get(reverse("profile_tab", args=["sahip", "izleme-listesi"]))
        self.assertContains(r, "Sonra Film")
        self.assertNotContains(r, "gizli tutuyor")

    def test_single_section(self):
        self.set_privacy(reviews_visibility=Profile.ONLY_ME)
        self.as_user(self.stranger)
        r = self.client.get(reverse("profile", args=["sahip"]))
        self.assertNotContains(r, "çok gizli düşünceler")
        self.assertContains(r, "incelemelerini gizli tutuyor")
        self.assertContains(r, "Favori Film")  # diğer bölümler açık
        r = self.client.get(reverse("profile_tab", args=["sahip", "izleme-listesi"]))
        self.assertContains(r, "Sonra Film")

    def test_stats_link_to_tabs(self):
        self.as_user(self.stranger)
        r = self.client.get(reverse("profile", args=["sahip"]))
        html = r.content.decode()
        for tab in ("izlediklerim", "incelemeler", "listeler", "takipciler", "takip-edilenler"):
            self.assertIn(f'href="{reverse("profile_tab", args=["sahip", tab])}"', html, tab)
        for label in ("bu yıl izlenen", "inceleme", "liste", "takipçi", "takip"):
            self.assertIn(label, html)
        stats = r.context["stat_links"]
        self.assertEqual([c for _, c, _, _ in stats], [2, 1, 1, 2, 1])
        # gizli bölümlerin sayısı yerine kilit
        self.set_privacy(reviews_visibility=Profile.ONLY_ME, lists_visibility=Profile.ONLY_ME)
        stats = self.client.get(reverse("profile", args=["sahip"])).context["stat_links"]
        self.assertEqual([c for _, c, _, _ in stats], [2, None, None, 2, 1])

    # ---- profil dışındaki yerler

    def test_hidden_reviews_everywhere(self):
        self.set_privacy(reviews_visibility=Profile.FOLLOWING)
        self.as_user(self.stranger)
        self.assertNotContains(self.client.get(self.film.get_absolute_url()), "çok gizli düşünceler")
        self.assertEqual(self.client.get(reverse("review_detail", args=[self.review.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse("like_review", args=[self.review.pk])).status_code, 404)
        r = self.client.get(reverse("review_replies", args=[self.review.pk]), HTTP_HX_REQUEST="true")
        self.assertEqual(r.status_code, 404)
        # takip ettiği kişi görür
        self.as_user(self.friend)
        self.assertContains(self.client.get(self.film.get_absolute_url()), "çok gizli düşünceler")
        self.assertEqual(self.client.get(reverse("review_detail", args=[self.review.pk])).status_code, 200)

    def test_hidden_watched_hides_rating_only_entries(self):
        self.set_privacy(watched_visibility=Profile.ONLY_ME)
        self.as_user(self.stranger)
        self.assertEqual(self.client.get(reverse("review_detail", args=[self.quick.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("review_detail", args=[self.review.pk])).status_code, 200)  # incelemeler açık

    def test_hidden_lists_everywhere(self):
        self.set_privacy(lists_visibility=Profile.ONLY_ME)
        self.as_user(self.stranger)
        self.assertNotContains(self.client.get(reverse("lists")), "Gizli liste")
        self.assertEqual(self.client.get(reverse("list_detail", args=[self.lst.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse("like_list", args=[self.lst.pk])).status_code, 404)
        self.as_user(self.owner)
        self.assertEqual(self.client.get(reverse("list_detail", args=[self.lst.pk])).status_code, 200)

    def test_friend_feed_respects_privacy(self):
        Follow.objects.create(follower=self.owner, following=self.stranger)  # akış için: yabancı sahibi zaten takip ediyor
        self.set_privacy(watched_visibility=Profile.ONLY_ME, reviews_visibility=Profile.ONLY_ME)
        self.as_user(self.stranger)
        feed_link = f'href="{reverse("profile", args=["sahip"])}"'  # akışta kişinin satırı
        self.assertNotContains(self.client.get(reverse("home")), feed_link)
        self.set_privacy(watched_visibility=Profile.EVERYONE, reviews_visibility=Profile.EVERYONE)
        self.assertContains(self.client.get(reverse("home")), feed_link)

    def test_settings_saves_privacy(self):
        self.as_user(self.owner)
        r = self.client.post(reverse("settings"), {
            "display_name": "Sahip", "bio": "", "email": "sahip@example.com", "is_private": "on",
            "watched_visibility": "herkes", "reviews_visibility": "takip", "watchlist_visibility": "ben",
            "lists_visibility": "herkes", "favorites_visibility": "herkes",
        })
        self.assertRedirects(r, reverse("settings"))
        p = Profile.objects.get(user=self.owner)
        self.assertTrue(p.is_private)
        # gizli profil açıkken bölüm seçimleri kilitli: gönderilse de değişmez
        self.assertEqual((p.reviews_visibility, p.watchlist_visibility), ("herkes", "herkes"))
        self.assertEqual(p.private_level, "takip")

    def test_section_choices_kept_while_private(self):
        self.set_privacy(reviews_visibility=Profile.FOLLOWING)
        self.as_user(self.owner)
        base = {"display_name": "", "bio": "", "email": "sahip@example.com",
                **{f"{s}_visibility": "herkes" for s in Profile.SECTIONS}}
        self.client.post(reverse("settings"), {**base, "is_private": "on", "private_level": "ben"})
        p = Profile.objects.get(user=self.owner)
        self.assertEqual((p.is_private, p.private_level, p.reviews_visibility), (True, "ben", "takip"))
        # kapatınca eski bölüm seçimi duruyor, artık yeni seçimler kaydedilir
        self.client.post(reverse("settings"), {**base, "reviews_visibility": "ben"})
        p.refresh_from_db()
        self.assertEqual((p.is_private, p.reviews_visibility), (False, "ben"))


def image_file(fmt="PNG", size=(900, 600), name="foto.png", exif=False):
    img = Image.new("RGB", size, (120, 40, 200))
    out = BytesIO()
    kwargs = {}
    if exif:
        e = Image.Exif()
        e[0x010F] = "Telefon Markası"  # Make
        kwargs["exif"] = e
    img.save(out, fmt, **kwargs)
    return SimpleUploadedFile(name, out.getvalue(), content_type=f"image/{fmt.lower()}")


class AvatarTests(TestCase):
    def setUp(self):
        self.media = tempfile.mkdtemp()
        self.override = override_settings(MEDIA_ROOT=self.media)
        self.override.enable()
        self.user = User.objects.create_user("foto", "foto@example.com", "Uzun-Sifre-1")
        self.client.force_login(self.user)

    def tearDown(self):
        self.override.disable()
        shutil.rmtree(self.media, ignore_errors=True)

    def post(self, **extra):
        data = {"display_name": "", "bio": "", "email": "foto@example.com", **{f"{s}_visibility": "herkes" for s in Profile.SECTIONS}}
        data.update(extra)
        return self.client.post(reverse("settings"), data)

    def files(self):
        return sorted(p.name for p in Path(self.media).rglob("*.jpg"))

    def test_upload_is_cropped_square_jpeg_without_exif(self):
        r = self.post(photo=image_file("JPEG", name="foto.jpg", exif=True))
        self.assertRedirects(r, reverse("settings"))
        p = Profile.objects.get(user=self.user)
        img = Image.open(p.avatar.path)
        self.assertEqual((img.format, img.size), ("JPEG", (400, 400)))
        self.assertFalse(img.getexif())
        # profilde ve üst menüde fotoğraf görünür
        self.assertContains(self.client.get(reverse("profile", args=["foto"])), p.avatar.url)

    def test_replace_and_remove_delete_old_files(self):
        self.post(photo=image_file())
        first = self.files()
        self.assertEqual(len(first), 1)
        self.post(photo=image_file(size=(300, 500)))
        second = self.files()
        self.assertEqual(len(second), 1)
        self.assertNotEqual(first, second)
        self.post(remove_photo="on")
        self.assertEqual(self.files(), [])
        self.assertFalse(Profile.objects.get(user=self.user).avatar)

    def test_rejects_non_images(self):
        r = self.post(photo=SimpleUploadedFile("x.png", b"bu bir resim degil", content_type="image/png"))
        self.assertContains(r, "Bu dosya okunamadı", status_code=400)
        self.assertEqual(self.files(), [])

    def test_rejects_large_files(self):
        big = SimpleUploadedFile("b.png", b"0" * (5 * 1024 * 1024 + 1), content_type="image/png")
        r = self.post(photo=big)
        self.assertContains(r, "en fazla 5 MB", status_code=400)

    def test_account_deletion_removes_photo(self):
        self.post(photo=image_file())
        self.assertEqual(len(self.files()), 1)
        self.client.post(reverse("delete_account"), {"confirm": "Uzun-Sifre-1"})
        self.assertFalse(User.objects.filter(pk=self.user.pk).exists())
        self.assertEqual(self.files(), [])


class FollowListTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user("merkez", "merkez@example.com", "Uzun-Sifre-1")
        cls.fan = User.objects.create_user("hayran", "hayran@example.com", "Uzun-Sifre-2")
        cls.shy = User.objects.create_user("utangac", "utangac@example.com", "Uzun-Sifre-3")
        cls.idol = User.objects.create_user("idol", "idol@example.com", "Uzun-Sifre-4")
        cls.visitor = User.objects.create_user("ziyaretci", "ziyaretci@example.com", "Uzun-Sifre-5")
        Follow.objects.create(follower=cls.fan, following=cls.owner)
        Follow.objects.create(follower=cls.shy, following=cls.owner)
        Follow.objects.create(follower=cls.owner, following=cls.idol)
        Profile.objects.filter(user=cls.shy).update(follows_visibility=Profile.ONLY_ME)

    def followers_url(self, who="merkez"):
        return reverse("profile_tab", args=[who, "takipciler"])

    def test_counts_link_to_lists(self):
        r = self.client.get(reverse("profile", args=["merkez"]))
        self.assertContains(r, f'href="{self.followers_url()}"')
        self.assertContains(r, f'href="{reverse("profile_tab", args=["merkez", "takip-edilenler"])}"')

    def test_lists(self):
        self.client.force_login(self.visitor)
        r = self.client.get(reverse("profile_tab", args=["merkez", "takip-edilenler"]))
        self.assertContains(r, "@idol")
        self.assertNotContains(r, "@hayran")
        r = self.client.get(self.followers_url())
        self.assertContains(r, "@hayran")
        self.assertContains(r, "＋ Takip et")

    def test_people_hiding_follows_are_left_out_of_others_lists(self):
        self.client.force_login(self.visitor)
        r = self.client.get(self.followers_url())
        self.assertNotContains(r, "@utangac")
        self.assertContains(r, "1 kişi takip bilgilerini gizlediği için listede görünmüyor")
        self.client.force_login(self.owner)  # kendi takipçilerini tam görür
        r = self.client.get(self.followers_url())
        self.assertContains(r, "@utangac")
        self.assertNotContains(r, "listede görünmüyor")

    def test_hidden_follow_lists(self):
        Profile.objects.filter(user=self.owner).update(follows_visibility=Profile.ONLY_ME)
        self.client.force_login(self.visitor)
        for tab in ("takipciler", "takip-edilenler"):
            r = self.client.get(reverse("profile_tab", args=["merkez", tab]))
            self.assertContains(r, "bu bölümü gizli tutuyor")
            self.assertNotContains(r, "@hayran")
            self.assertNotContains(r, "@idol")
        self.client.force_login(self.owner)
        self.assertContains(self.client.get(self.followers_url()), "@hayran")

    def test_private_profile_hides_follow_lists(self):
        Profile.objects.filter(user=self.owner).update(is_private=True)  # takip ettiği idol görür, ziyaretçi göremez
        self.client.force_login(self.visitor)
        self.assertContains(self.client.get(self.followers_url()), "bu bölümü gizli tutuyor")
        self.client.force_login(self.idol)
        self.assertContains(self.client.get(self.followers_url()), "@hayran")

    def test_follow_button_toggles_in_place(self):
        self.client.force_login(self.visitor)
        url = reverse("toggle_follow", args=["hayran"])
        r = self.client.post(url, HTTP_HX_REQUEST="true")
        self.assertContains(r, "Takip ediliyor")
        self.assertTrue(Follow.objects.filter(follower=self.visitor, following=self.fan).exists())
        r = self.client.post(url, HTTP_HX_REQUEST="true")
        self.assertContains(r, "＋ Takip et")
        self.assertFalse(Follow.objects.filter(follower=self.visitor, following=self.fan).exists())
        # htmx olmadan eskisi gibi profile döner
        self.assertRedirects(self.client.post(url), reverse("profile", args=["hayran"]), fetch_redirect_response=False)
