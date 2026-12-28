import base64
import io
import json
import time
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import GoogleAccount

User = get_user_model()


class PasswordResetTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user("unutkan", email="unutkan@example.com", password="eski-parola-123")
        cls.no_mail = User.objects.create_user("epostasiz", password="eski-parola-123")

    def setUp(self):
        cache.clear()

    def test_login_page_has_forgot_link_and_google_button(self):
        html = self.client.get(reverse("login")).content.decode()
        self.assertIn(reverse("password_reset"), html)
        self.assertIn("Şifremi unuttum", html)
        self.assertIn("Google ile devam et", html)

    def test_reset_by_username_sends_mail_to_account_email(self):
        r = self.client.post(reverse("password_reset"), {"email": "UNUTKAN"})
        self.assertRedirects(r, reverse("password_reset_done"))
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["unutkan@example.com"])
        self.assertIn("/sifre-yenile/", mail.outbox[0].body)

    def test_reset_by_email_works_too(self):
        self.client.post(reverse("password_reset"), {"email": "unutkan@example.com"})
        self.assertEqual(len(mail.outbox), 1)

    def test_unknown_or_mailless_account_shows_same_page_without_mail(self):
        for value in ("kimse-yok", "epostasiz"):
            r = self.client.post(reverse("password_reset"), {"email": value})
            self.assertRedirects(r, reverse("password_reset_done"))
        self.assertEqual(len(mail.outbox), 0)

    def test_link_sets_new_password_and_logs_in(self):
        self.client.post(reverse("password_reset"), {"email": "unutkan"})
        link = next(line for line in mail.outbox[0].body.splitlines() if "/sifre-yenile/" in line)
        r = self.client.get(urlsplit(link).path, follow=True)  # Django jetonu oturuma alıp adresten çıkarır
        self.assertContains(r, "Yeni şifreni belirle")
        r = self.client.post(r.redirect_chain[-1][0], {"new_password1": "yepyeni-parola-987", "new_password2": "yepyeni-parola-987"})
        self.assertRedirects(r, reverse("password_reset_complete"), fetch_redirect_response=False)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("yepyeni-parola-987"))
        self.assertEqual(int(self.client.session["_auth_user_id"]), self.user.pk)

    def test_same_account_gets_at_most_three_mails_an_hour(self):
        for _ in range(5):
            self.client.post(reverse("password_reset"), {"email": "unutkan"})
        self.assertEqual(len(mail.outbox), 3)


def fake_token(claims):
    payload = base64.urlsafe_b64encode(json.dumps(claims).encode()).rstrip(b"=").decode()
    body = json.dumps({"access_token": "x", "id_token": f"h.{payload}.s"}).encode()
    return mock.MagicMock(__enter__=lambda s: io.BytesIO(body), __exit__=lambda *a: None)


@override_settings(GOOGLE_CLIENT_ID="istemci.apps.googleusercontent.com", GOOGLE_CLIENT_SECRET="gizli")
class GoogleLoginTests(TestCase):
    def setUp(self):
        cache.clear()

    def claims(self, **extra):
        return {"aud": "istemci.apps.googleusercontent.com", "iss": "https://accounts.google.com", "exp": time.time() + 600,
                "sub": "google-123", "email": "Ayse.Yilmaz@gmail.com", "email_verified": True, "name": "Ayşe Yılmaz", **extra}

    def start(self, next_url=""):
        r = self.client.get(reverse("google_start") + (f"?next={next_url}" if next_url else ""))
        self.assertEqual(r.status_code, 302)
        query = parse_qs(urlsplit(r["Location"]).query)
        self.assertEqual(query["code_challenge_method"], ["S256"])
        return query["state"][0]

    def finish(self, state, claims):
        with mock.patch("core.accounts.urllib.request.urlopen", return_value=fake_token(claims)):
            return self.client.get(reverse("google_callback"), {"state": state, "code": "kod"})

    def test_new_google_user_gets_account_and_is_logged_in(self):
        r = self.finish(self.start("/filmler/"), self.claims())
        self.assertRedirects(r, "/filmler/", fetch_redirect_response=False)
        user = User.objects.get(google__sub="google-123")
        self.assertEqual(user.username, "Ayse.Yilmaz")
        self.assertEqual(user.profile.display_name, "Ayşe Yılmaz")
        self.assertFalse(user.has_usable_password())
        self.assertEqual(int(self.client.session["_auth_user_id"]), user.pk)

    def test_returning_google_user_logs_into_same_account(self):
        self.finish(self.start(), self.claims())
        self.client.logout()
        self.finish(self.start(), self.claims())
        self.assertEqual(User.objects.filter(google__sub="google-123").count(), 1)
        self.assertEqual(User.objects.count(), 1)

    def test_wrong_state_is_rejected(self):
        self.start()
        r = self.finish("baska-state", self.claims())
        self.assertRedirects(r, reverse("login"), fetch_redirect_response=False)
        self.assertFalse(User.objects.exists())

    def test_token_for_another_app_is_rejected(self):
        self.finish(self.start(), self.claims(aud="baska-uygulama"))
        self.assertFalse(User.objects.exists())

    def test_same_email_does_not_take_over_existing_account(self):
        owner = User.objects.create_user("sahip", email="ayse.yilmaz@gmail.com", password="x-pass-123")
        self.finish(self.start(), self.claims())
        self.assertFalse(GoogleAccount.objects.filter(user=owner).exists())
        self.assertNotEqual(int(self.client.session["_auth_user_id"]), owner.pk)

    def test_logged_in_user_links_google_from_settings(self):
        user = User.objects.create_user("baglayan", password="x-pass-123")
        self.client.force_login(user)
        r = self.finish(self.start(), self.claims())
        self.assertRedirects(r, reverse("settings"), fetch_redirect_response=False)
        self.assertEqual(user.google.sub, "google-123")
        self.client.logout()
        self.finish(self.start(), self.claims())
        self.assertEqual(int(self.client.session["_auth_user_id"]), user.pk)

    def test_unlink_needs_a_password(self):
        self.finish(self.start(), self.claims())
        self.client.post(reverse("google_unlink"))
        self.assertTrue(GoogleAccount.objects.exists())


class GoogleNotConfiguredTests(TestCase):
    @override_settings(GOOGLE_CLIENT_ID="", GOOGLE_CLIENT_SECRET="")
    def test_button_explains_it_is_not_set_up(self):
        r = self.client.get(reverse("google_start"), follow=True)
        self.assertContains(r, "Google ile giriş henüz ayarlanmadı")


class SignupCodeTests(TestCase):
    """Hesap, e-postaya giden 6 haneli kod girilince açılır."""

    data = {"username": "kodlu", "email": "kodlu@example.com", "password1": "Uzun-Sifre-8812", "password2": "Uzun-Sifre-8812"}

    def setUp(self):
        cache.clear()

    def start(self, **extra):
        r = self.client.post(reverse("signup"), {**self.data, **extra})
        self.assertRedirects(r, reverse("signup_verify"), fetch_redirect_response=False)
        return mail.outbox[-1].subject.rsplit(" ", 1)[-1]

    def test_code_is_mailed_and_account_waits_for_it(self):
        code = self.start()
        self.assertRegex(code, r"^\d{6}$")
        self.assertEqual(mail.outbox[-1].to, ["kodlu@example.com"])
        self.assertIn(code, mail.outbox[-1].body)
        self.assertFalse(User.objects.filter(username="kodlu").exists())
        page = self.client.get(reverse("signup_verify")).content.decode()
        self.assertIn("ko•••@example.com", page)
        self.assertNotIn(code, page)

    def test_right_code_opens_account_and_logs_in(self):
        code = self.start()
        r = self.client.post(reverse("signup_verify"), {"code": f"{code[:3]} {code[3:]}"})
        self.assertRedirects(r, reverse("home"), fetch_redirect_response=False)
        user = User.objects.get(username="kodlu")
        self.assertEqual(user.email, "kodlu@example.com")
        self.assertTrue(user.check_password("Uzun-Sifre-8812"))
        self.assertEqual(int(self.client.session["_auth_user_id"]), user.pk)
        self.assertNotIn("kayit_bekleyen", self.client.session)

    def test_wrong_code_counts_down_then_locks(self):
        code = self.start()
        wrong = "000000" if code != "000000" else "111111"
        for left in (4, 3, 2, 1):
            r = self.client.post(reverse("signup_verify"), {"code": wrong})
            self.assertContains(r, f"{left} deneme hakkın kaldı", status_code=400)
        self.client.post(reverse("signup_verify"), {"code": wrong})
        r = self.client.post(reverse("signup_verify"), {"code": code})
        self.assertContains(r, "Çok fazla yanlış deneme", status_code=400)
        self.assertFalse(User.objects.filter(username="kodlu").exists())

    def test_expired_code_is_refused(self):
        code = self.start()
        session = self.client.session
        session["kayit_bekleyen"]["expires"] = time.time() - 1
        session.save()
        r = self.client.post(reverse("signup_verify"), {"code": code})
        self.assertContains(r, "süresi doldu", status_code=400)

    def test_resend_waits_a_minute_then_sends_new_code(self):
        first = self.start()
        r = self.client.post(reverse("signup_verify"), {"yeniden": "1"})
        self.assertContains(r, "saniye bekle", status_code=400)
        session = self.client.session
        session["kayit_bekleyen"]["sent"] = time.time() - 61
        session.save()
        self.client.post(reverse("signup_verify"), {"yeniden": "1"})
        self.assertEqual(len(mail.outbox), 2)
        second = mail.outbox[-1].subject.rsplit(" ", 1)[-1]
        if second != first:
            r = self.client.post(reverse("signup_verify"), {"code": first})
            self.assertEqual(r.status_code, 400)
        self.client.post(reverse("signup_verify"), {"code": second})
        self.assertTrue(User.objects.filter(username="kodlu").exists())

    def test_email_is_required_and_unique(self):
        r = self.client.post(reverse("signup"), {**self.data, "email": ""})
        self.assertEqual(r.status_code, 200)
        User.objects.create_user("eski", email="KODLU@example.com", password="x-pass-123")
        r = self.client.post(reverse("signup"), self.data)
        self.assertContains(r, "başka bir hesapta kullanılıyor")
        self.assertContains(r, f'<a href="{reverse("password_reset")}"')  # bağlantı olarak, kaçışsız
        self.assertEqual(len(mail.outbox), 0)

    def test_verify_page_without_signup_goes_back(self):
        self.assertRedirects(self.client.get(reverse("signup_verify")), reverse("signup"))

    def test_mail_failure_shows_message(self):
        with mock.patch("core.accounts.send_mail", side_effect=OSError("baglanti yok")):
            r = self.client.post(reverse("signup"), self.data)
        self.assertContains(r, "Doğrulama e-postası gönderilemedi")
        self.assertNotIn("kayit_bekleyen", self.client.session)


class EmailLoginTests(TestCase):
    """Giriş e-posta ile; e-postası olmayan eski hesaplar kullanıcı adıyla girmeye devam eder."""

    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user("epostali", email="Epostali@Example.com", password="Uzun-Sifre-8812")

    def login(self, who, password="Uzun-Sifre-8812"):
        return self.client.post(reverse("login"), {"username": who, "password": password})

    def test_email_logs_in_case_insensitive(self):
        r = self.login("  epostali@example.COM ")
        self.assertRedirects(r, reverse("home"), fetch_redirect_response=False)
        self.assertEqual(int(self.client.session["_auth_user_id"]), self.user.pk)

    def test_wrong_password_says_email_or_password(self):
        r = self.login("epostali@example.com", "yanlis-sifre-1")
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "E-posta ya da şifre yanlış.")
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_old_account_without_email_uses_username(self):
        User.objects.create_user("eskihesap", password="Uzun-Sifre-8812")
        r = self.login("eskihesap")
        self.assertRedirects(r, reverse("home"), fetch_redirect_response=False)

    def test_shared_email_does_not_log_in(self):
        User.objects.create_user("ikinci", email="epostali@example.com", password="Uzun-Sifre-8812")
        r = self.login("epostali@example.com")
        self.assertEqual(r.status_code, 200)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_inactive_account_cannot_log_in_by_email(self):
        self.user.is_active = False
        self.user.save()
        self.assertEqual(self.login("epostali@example.com").status_code, 200)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_email_and_username_share_the_attempt_limit(self):
        for i in range(10):
            self.login("epostali@example.com" if i % 2 else "epostali", "yanlis-sifre-1")
        r = self.login("epostali@example.com")
        self.assertEqual(r.status_code, 429)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_existing_sessions_stay_logged_in(self):
        self.client.force_login(self.user, backend="django.contrib.auth.backends.ModelBackend")
        self.assertEqual(self.client.get(reverse("settings")).status_code, 200)


class DeleteAccountTests(TestCase):
    """Ayarlar'dan hesap silme: onay ister, her şeyi siler, oturumu kapatır."""

    def setUp(self):
        cache.clear()
        from .models import Comment, Favorite, Follow, Review, Title, TitleState, UserList
        self.user = User.objects.create_user("silinecek", email="sil@example.com", password="Uzun-Sifre-8812")
        other = User.objects.create_user("kalan", password="Uzun-Sifre-8812")
        film = Title.objects.create(name="Silme Filmi", kind=Title.FILM)
        theirs = Review.objects.create(user=other, title=film, watched_on="2026-01-01", text="kalan inceleme")
        Review.objects.create(user=self.user, title=film, watched_on="2026-01-02", text="benim incelemem")
        Comment.objects.create(user=self.user, review=theirs, text="benim yanitim")
        Favorite.objects.create(user=self.user, title=film)
        TitleState.objects.create(user=self.user, title=film, watched=True, rating=8)
        UserList.objects.create(user=self.user, name="Listem")
        Follow.objects.create(follower=self.user, following=other)
        Follow.objects.create(follower=other, following=self.user)
        self.models = (Comment, Favorite, Follow, Review, TitleState, UserList)
        self.client.force_login(self.user)
        self.url = reverse("delete_account")

    def test_settings_shows_delete_section(self):
        r = self.client.get(reverse("settings"))
        self.assertContains(r, 'id="hesap-sil"')
        self.assertContains(r, f'action="{self.url}"')
        # Hata sonrası adres /ayarlar/hesabi-sil/ olur; profil formu yine Ayarlar'a gitmeli
        r = self.client.post(self.url, {"confirm": "yanlis-sifre"})
        self.assertContains(r, f'action="{reverse("settings")}"', status_code=400)

    def test_wrong_password_keeps_everything(self):
        r = self.client.post(self.url, {"confirm": "yanlis-sifre"})
        self.assertEqual(r.status_code, 400)
        self.assertContains(r, "Parola yanlış.", status_code=400)
        self.assertTrue(User.objects.filter(pk=self.user.pk).exists())
        self.assertIn("_auth_user_id", self.client.session)

    def test_right_password_deletes_all_and_logs_out(self):
        Comment, Favorite, Follow, Review, TitleState, UserList = self.models
        r = self.client.post(self.url, {"confirm": "Uzun-Sifre-8812"})
        self.assertRedirects(r, reverse("home"), fetch_redirect_response=False)
        self.assertFalse(User.objects.filter(username="silinecek").exists())
        self.assertNotIn("_auth_user_id", self.client.session)
        for model in (Comment, Favorite, Review, TitleState, UserList):
            self.assertFalse(model.objects.filter(user__username="silinecek").exists(), model.__name__)
        self.assertEqual(Follow.objects.count(), 0)
        self.assertTrue(Review.objects.filter(text="kalan inceleme").exists())  # başkalarının içeriği kalır
        self.assertTrue(User.objects.filter(username="kalan").exists())

    def test_google_only_account_confirms_with_username(self):
        self.user.set_unusable_password()
        self.user.save()
        GoogleAccount.objects.create(user=self.user, sub="g-123", email="sil@example.com")
        self.client.force_login(self.user)
        self.assertContains(self.client.get(reverse("settings")), "kullanıcı adını yaz")
        self.assertEqual(self.client.post(self.url, {"confirm": "baskasi"}).status_code, 400)
        self.client.post(self.url, {"confirm": "SILINECEK"})
        self.assertFalse(User.objects.filter(username="silinecek").exists())
        self.assertFalse(GoogleAccount.objects.filter(sub="g-123").exists())

    def test_attempts_are_limited(self):
        for _ in range(5):
            self.client.post(self.url, {"confirm": "yanlis-sifre"})
        r = self.client.post(self.url, {"confirm": "Uzun-Sifre-8812"})
        self.assertEqual(r.status_code, 429)
        self.assertTrue(User.objects.filter(pk=self.user.pk).exists())

    def test_staff_cannot_delete_here(self):
        self.user.is_staff = True
        self.user.save()
        self.client.post(self.url, {"confirm": "Uzun-Sifre-8812"})
        self.assertTrue(User.objects.filter(pk=self.user.pk).exists())

    def test_get_is_not_allowed_and_anonymous_is_sent_to_login(self):
        self.assertEqual(self.client.get(self.url).status_code, 405)
        self.client.logout()
        r = self.client.post(self.url, {"confirm": "Uzun-Sifre-8812"})
        self.assertTrue(r["Location"].startswith(reverse("login")))
        self.assertTrue(User.objects.filter(pk=self.user.pk).exists())
        # Girişten sonra yalnız POST kabul eden adrese değil, Ayarlar'a dönülür
        r = self.client.post(reverse("login") + "?next=" + self.url, {"username": "sil@example.com", "password": "Uzun-Sifre-8812"})
        self.assertRedirects(r, reverse("settings"), fetch_redirect_response=False)
