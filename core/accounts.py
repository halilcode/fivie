"""Hesap işleri: e-posta kodlu kayıt, şifremi unuttum ve Google ile giriş.

Google ile giriş ek paket kullanmaz; OAuth 2.0 "authorization code" akışı (PKCE ile) elle yapılır:
  1. google_start: rastgele state ve PKCE doğrulayıcısı oturuma yazılır, kullanıcı Google'a gönderilir.
  2. google_callback: Google kodla geri döner; state karşılaştırılır, kod sunucudan sunucuya jetonla değiştirilir.
     Jeton doğrudan Google'dan HTTPS ile alındığı için içindeki kimlik bilgisine güvenilir (Google'ın önerdiği yol);
     yine de kime verildiği (aud), kimin verdiği (iss) ve süresi kontrol edilir.
"""
import base64
import hashlib
import json
import re
import secrets
import smtplib
import time
import urllib.error
import urllib.parse
import urllib.request

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model, login
from django.contrib.auth import views as auth_views
from django.contrib.auth.hashers import make_password
from django.core.mail import send_mail
from django.db import IntegrityError, transaction
from django.shortcuts import redirect, render
from django.template.loader import render_to_string
from django.utils.crypto import salted_hmac
from django.urls import reverse, reverse_lazy
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from . import throttle
from .forms import NewPasswordForm, ResetRequestForm, SignupForm, email_taken
from .models import GoogleAccount
from .views import SIGNUP_LIMIT, SIGNUP_WINDOW, post_login_required, safe_after_login

User = get_user_model()

# ---------------------------------------------------------------- e-posta kodlu kayıt
# Form doldurulunca hesap hemen açılmaz: bilgiler (parola yalnız özetiyle) oturumda bekler, e-postaya 6 haneli kod gider.
# Kod doğru girilince hesap açılır. Böylece doğrulanmamış hesaplar hiç oluşmaz, kullanıcı adları boşuna tutulmaz.

PENDING = "kayit_bekleyen"
CODE_TTL = 15 * 60           # kod 15 dakika geçerli
CODE_ATTEMPTS = 5            # bir koda en fazla 5 yanlış deneme
RESEND_GAP = 60              # yeni kod en erken 1 dakika sonra
SEND_IP_LIMIT, SEND_EMAIL_LIMIT, SEND_WINDOW = 10, 5, 60 * 60


def code_digest(code, email):
    return salted_hmac("fivie-kayit-kodu", f"{email.lower()}:{code}").hexdigest()


def mask_email(email):
    name, _, domain = email.partition("@")
    shown = name[:2] if len(name) > 3 else name[:1]
    return f"{shown}{'•' * min(max(len(name) - len(shown), 1), 6)}@{domain}"


def send_code(request, pending):
    """Yeni kod üretip e-postayla gönderir; oturumdaki bekleyen kaydı günceller. Gönderilemezse False."""
    ip = throttle.client_ip(request)
    if (throttle.over(f"kod-ip:{ip}", SEND_IP_LIMIT, SEND_WINDOW)
            or throttle.over(f"kod-eposta:{pending['email'].lower()}", SEND_EMAIL_LIMIT, SEND_WINDOW)):
        return "limit"
    code = f"{secrets.randbelow(10 ** 6):06d}"
    ctx = {"code": code, "username": pending["username"], "minutes": CODE_TTL // 60}
    try:
        send_mail(render_to_string("registration/signup_code_subject.txt", ctx).strip(),
                  render_to_string("registration/signup_code_email.txt", ctx),
                  None, [pending["email"]])
    except (smtplib.SMTPException, OSError):
        return "error"
    pending.update(code=code_digest(code, pending["email"]), expires=time.time() + CODE_TTL, attempts=0, sent=time.time())
    request.session[PENDING] = pending
    return "ok"


SEND_ERRORS = {
    "limit": "Kısa sürede çok fazla kod istendi. Biraz sonra yeniden dene.",
    "error": "Doğrulama e-postası gönderilemedi. Adresi kontrol et ya da biraz sonra yeniden dene.",
}


def signup(request):
    if request.user.is_authenticated:
        return redirect("home")
    form = SignupForm(request.POST or None)
    signup_key = f"kayit:{throttle.client_ip(request)}"
    if request.method == "POST":
        if throttle.blocked(signup_key, SIGNUP_LIMIT):
            form.is_valid()
            form.add_error(None, "Bu bağlantıdan kısa sürede çok fazla hesap açıldı. Bir saat sonra yeniden dene.")
            return render(request, "registration/signup.html", {"form": form}, status=429)
        if form.is_valid():
            pending = {
                "username": form.cleaned_data["username"],
                "email": form.cleaned_data["email"],
                "password": make_password(form.cleaned_data["password1"]),
                "next": safe_next(request, request.POST.get("next", "")),
            }
            result = send_code(request, pending)
            if result == "ok":
                return redirect("signup_verify")
            form.add_error(None, SEND_ERRORS[result])
            return render(request, "registration/signup.html", {"form": form}, status=429 if result == "limit" else 200)
    return render(request, "registration/signup.html", {"form": form, "next": request.GET.get("next", "")})


def signup_verify(request):
    pending = request.session.get(PENDING)
    if not pending or request.user.is_authenticated:
        return redirect("signup")
    error = None
    if request.method == "POST" and "yeniden" in request.POST:
        wait = int(RESEND_GAP - (time.time() - pending["sent"]))
        if wait > 0:
            error = f"Yeni kod için {wait} saniye bekle."
        else:
            result = send_code(request, pending)
            if result == "ok":
                messages.success(request, "Yeni kodu gönderdik.")
                return redirect("signup_verify")
            error = SEND_ERRORS[result]
    elif request.method == "POST":
        code = re.sub(r"\D", "", request.POST.get("code", ""))
        if time.time() > pending["expires"]:
            error = "Kodun süresi doldu. Aşağıdan yeni kod iste."
        elif pending["attempts"] >= CODE_ATTEMPTS:
            error = "Çok fazla yanlış deneme yapıldı. Aşağıdan yeni kod iste."
        elif not secrets.compare_digest(code_digest(code, pending["email"]), pending["code"]):
            pending["attempts"] += 1
            request.session[PENDING] = pending
            left = CODE_ATTEMPTS - pending["attempts"]
            error = f"Kod yanlış. {left} deneme hakkın kaldı." if left else "Kod yanlış. Aşağıdan yeni kod iste."
        else:
            return finish_signup(request, pending)
    return render(request, "registration/signup_verify.html", {
        "email": mask_email(pending["email"]),
        "error": error,
        "resend_in": max(0, int(RESEND_GAP - (time.time() - pending["sent"]))),
    }, status=400 if error else 200)


def finish_signup(request, pending):
    """Kod doğru: hesabı aç ve giriş yaptır. Bu arada kullanıcı adı ya da e-posta alındıysa baştan başlatır."""
    signup_key = f"kayit:{throttle.client_ip(request)}"
    taken = (User.objects.filter(username__iexact=pending["username"]).exists() or email_taken(pending["email"]))
    if taken or throttle.blocked(signup_key, SIGNUP_LIMIT):
        request.session.pop(PENDING, None)
        messages.error(request, "Bu kullanıcı adı ya da e-posta az önce alındı. Başka bir tane dene."
                       if taken else "Bu bağlantıdan kısa sürede çok fazla hesap açıldı. Bir saat sonra yeniden dene.")
        return redirect("signup")
    try:
        with transaction.atomic():
            user = User(username=pending["username"], email=pending["email"], password=pending["password"])
            user.save()
    except IntegrityError:
        request.session.pop(PENDING, None)
        messages.error(request, "Bu kullanıcı adı az önce alındı. Başka bir tane dene.")
        return redirect("signup")
    request.session.pop(PENDING, None)
    throttle.hit(signup_key, SIGNUP_WINDOW)
    login(request, user, backend=BACKEND)
    messages.success(request, f"Aramıza hoş geldin, {user.username}! 🍿 İlk puanını vermeye ne dersin?")
    return redirect(pending.get("next") or "home")


# ---------------------------------------------------------------- şifremi unuttum

RESET_IP_LIMIT, RESET_ACCOUNT_LIMIT, RESET_WINDOW = 10, 3, 60 * 60


# Şablon adları "reset_" ile başlar: "password_reset_*" adları Django yönetim panelinin kendi şablonlarıyla çakışır,
# panel uygulaması önce yüklendiği için onlar seçilirdi.
class PasswordResetView(auth_views.PasswordResetView):
    """Kullanıcı adı ya da e-posta alır. Hesap olsun olmasın aynı "gönderildi" sayfası çıkar (kimin üye olduğu anlaşılmasın).
    Aynı bağlantıdan saatte 10, aynı hesaba saatte 3 istekten fazlası gönderilmez."""
    form_class = ResetRequestForm
    template_name = "registration/reset_form.html"
    email_template_name = "registration/reset_email.txt"
    subject_template_name = "registration/reset_subject.txt"
    success_url = reverse_lazy("password_reset_done")

    def form_valid(self, form):
        ip_key = f"sifre-ip:{throttle.client_ip(self.request)}"
        if throttle.over(ip_key, RESET_IP_LIMIT, RESET_WINDOW):
            form.add_error(None, "Kısa sürede çok fazla istek geldi. Bir saat sonra yeniden dene.")
            return self.render_to_response(self.get_context_data(form=form), status=429)
        if throttle.over(f"sifre-hesap:{form.cleaned_data['email'].lower()}", RESET_ACCOUNT_LIMIT, RESET_WINDOW):
            return redirect(self.success_url)  # sessizce: aynı kişiye e-posta yağmasın
        return super().form_valid(form)


class PasswordResetDoneView(auth_views.PasswordResetDoneView):
    template_name = "registration/reset_done.html"


class PasswordResetConfirmView(auth_views.PasswordResetConfirmView):
    form_class = NewPasswordForm
    template_name = "registration/reset_confirm.html"
    post_reset_login = True
    post_reset_login_backend = "django.contrib.auth.backends.ModelBackend"
    success_url = reverse_lazy("password_reset_complete")


class PasswordResetCompleteView(auth_views.PasswordResetCompleteView):
    template_name = "registration/reset_complete.html"


# ---------------------------------------------------------------- Google ile giriş

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_ISSUERS = {"https://accounts.google.com", "accounts.google.com"}
SESSION_KEY = "google_oauth"
BACKEND = "django.contrib.auth.backends.ModelBackend"


def google_ready():
    return bool(settings.GOOGLE_CLIENT_ID and settings.GOOGLE_CLIENT_SECRET)


def callback_url(request):
    return request.build_absolute_uri(reverse("google_callback"))


def safe_next(request, url):
    """Girişten sonra dönülecek adres: yalnız bu sitedense ve bir işlem adresi değilse."""
    if not url or not url_has_allowed_host_and_scheme(url, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        return ""
    parts = urllib.parse.urlsplit(url)
    path = safe_after_login(parts.path)
    return path + (f"?{parts.query}" if parts.query and path == parts.path else "")


def google_start(request):
    """Google'a gönderir. Giriş yapmış biri gelirse Google hesabı onun hesabına bağlanır (Ayarlar'dan)."""
    if not google_ready():
        messages.error(request, "Google ile giriş henüz ayarlanmadı.")
        return redirect("settings" if request.user.is_authenticated else "login")
    verifier = secrets.token_urlsafe(64)
    state = secrets.token_urlsafe(32)
    request.session[SESSION_KEY] = {
        "state": state,
        "verifier": verifier,
        "next": safe_next(request, request.GET.get("next", "")),
        "link": request.user.is_authenticated,
    }
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    params = {
        "client_id": settings.GOOGLE_CLIENT_ID,
        "redirect_uri": callback_url(request),
        "response_type": "code",
        "scope": "openid email profile",
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "prompt": "select_account",
    }
    return redirect(f"{GOOGLE_AUTH_URL}?{urllib.parse.urlencode(params)}")


def exchange_code(request, code, verifier):
    """Kodu Google'dan jetona çevirir, kimlik bilgisini (sub, e-posta, ad) döndürür. Sorun varsa None."""
    body = urllib.parse.urlencode({
        "code": code,
        "client_id": settings.GOOGLE_CLIENT_ID,
        "client_secret": settings.GOOGLE_CLIENT_SECRET,
        "redirect_uri": callback_url(request),
        "grant_type": "authorization_code",
        "code_verifier": verifier,
    }).encode()
    req = urllib.request.Request(GOOGLE_TOKEN_URL, data=body, headers={"Content-Type": "application/x-www-form-urlencoded"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            token = json.load(r)
        payload = token["id_token"].split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except (urllib.error.URLError, TimeoutError, KeyError, IndexError, ValueError):
        return None
    if (claims.get("aud") != settings.GOOGLE_CLIENT_ID or claims.get("iss") not in GOOGLE_ISSUERS
            or int(claims.get("exp", 0)) < time.time() or not claims.get("sub")):
        return None
    return claims


def username_for(claims):
    """Google'dan gelen adres ya da addan, sitede kullanılmayan bir kullanıcı adı üretir."""
    base = (claims.get("email") or "").split("@")[0] or claims.get("given_name") or "sinefil"
    base = re.sub(r"[^A-Za-z0-9_.+-]", "", base.translate(str.maketrans("çğıöşüÇĞİÖŞÜ", "cgiosuCGIOSU")))[:24] or "sinefil"
    name, n = base, 1
    while User.objects.filter(username__iexact=name).exists():
        n += 1
        name = f"{base}{n}"
    return name


def google_callback(request):
    data = request.session.pop(SESSION_KEY, None)
    state = request.GET.get("state", "")
    if not data or not state or not secrets.compare_digest(state, data["state"]):
        messages.error(request, "Google ile giriş yarıda kaldı, yeniden dene.")
        return redirect("login")
    if request.GET.get("error") or not request.GET.get("code"):
        messages.error(request, "Google ile giriş iptal edildi.")
        return redirect("settings" if data["link"] else "login")
    claims = exchange_code(request, request.GET["code"], data["verifier"])
    if not claims:
        messages.error(request, "Google'dan bilgi alınamadı, biraz sonra yeniden dene.")
        return redirect("settings" if data["link"] else "login")

    sub = claims["sub"]
    email = claims.get("email", "") if claims.get("email_verified") else ""
    linked = GoogleAccount.objects.select_related("user").filter(sub=sub).first()

    # Ayarlar'dan bağlama: giriş yapmış kullanıcının hesabına
    if data["link"]:
        if not request.user.is_authenticated:
            return redirect("login")
        if linked and linked.user_id != request.user.pk:
            messages.error(request, "Bu Google hesabı başka bir fivie hesabına bağlı.")
        elif hasattr(request.user, "google") and request.user.google.sub != sub:
            messages.error(request, "Hesabına zaten başka bir Google hesabı bağlı.")
        else:
            GoogleAccount.objects.update_or_create(user=request.user, defaults={"sub": sub, "email": email})
            messages.success(request, "Google hesabın bağlandı. Artık Google ile de giriş yapabilirsin.")
        return redirect("settings")

    if linked:
        if not linked.user.is_active:
            messages.error(request, "Bu hesap kapatılmış.")
            return redirect("login")
        login(request, linked.user, backend=BACKEND)
        messages.success(request, f"Tekrar hoş geldin, {linked.user.profile.name}! 🎬")
        return redirect(data["next"] or "home")

    # Yeni hesap. Aynı e-postalı bir hesap olsa bile kendiliğinden birleştirilmez: fivie'de e-postalar doğrulanmadığı için
    # biri başkasının adresiyle önceden hesap açıp o kişinin Google girişini ele geçirebilirdi. Bağlama Ayarlar'dan yapılır.
    signup_key = f"kayit:{throttle.client_ip(request)}"
    if throttle.blocked(signup_key, SIGNUP_LIMIT):
        messages.error(request, "Bu bağlantıdan kısa sürede çok fazla hesap açıldı. Bir saat sonra yeniden dene.")
        return redirect("login")
    try:
        with transaction.atomic():
            user = User(username=username_for(claims), email=email)
            user.set_unusable_password()
            user.save()
            user.profile.display_name = (claims.get("name") or "")[:60]
            user.profile.save()
            GoogleAccount.objects.create(user=user, sub=sub, email=email)
    except IntegrityError:  # aynı anda iki kez geldiyse
        messages.error(request, "Bir şeyler ters gitti, yeniden dene.")
        return redirect("login")
    throttle.hit(signup_key, SIGNUP_WINDOW)
    login(request, user, backend=BACKEND)
    messages.success(request, f"Aramıza hoş geldin, {user.profile.name}! 🍿 Kullanıcı adın @{user.username}, Ayarlar'dan görebilirsin.")
    return redirect(data["next"] or "home")


@post_login_required
@require_POST
def google_unlink(request):
    """Google bağlantısını kaldırır. Parolası olmayan hesapta kaldırılamaz (yoksa hesaba giriş yolu kalmaz)."""
    if not request.user.has_usable_password():
        messages.error(request, "Önce bir parola belirle (Şifremi unuttum ile), sonra Google bağlantısını kaldırabilirsin.")
    else:
        GoogleAccount.objects.filter(user=request.user).delete()
        messages.success(request, "Google bağlantısı kaldırıldı.")
    return redirect("settings")
