"""fivie — Django ayarları."""

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

# .env dosyasındaki ANAHTAR=değer satırlarını ortam değişkenlerine yükle (varsa)
_env = BASE_DIR / ".env"
if _env.exists():
    for _line in _env.read_text(encoding="utf-8").splitlines():
        _line = _line.strip()
        if _line and not _line.startswith("#") and "=" in _line:
            _k, _v = _line.split("=", 1)
            os.environ.setdefault(_k.strip(), _v.strip().strip('"').strip("'"))

# Geliştirme için varsayılanlar; canlıda ortam değişkenleriyle verilmeli.
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "dev-only-insecure-key-change-me")
DEBUG = os.environ.get("DJANGO_DEBUG", "1") == "1"
ALLOWED_HOSTS = [h for h in os.environ.get("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1").split(",") if h]
# Dışarıdan https ile açılınca (ör. ngrok) formlar CSRF'e takılmasın: "https://*.ngrok-free.app" gibi
CSRF_TRUSTED_ORIGINS = [o for o in os.environ.get("DJANGO_CSRF_TRUSTED_ORIGINS", "").split(",") if o]
# ngrok gibi bir tünelin arkasındaysa adresler https olarak yazılsın (paylaşım önizlemesindeki og:url gibi)
BEHIND_PROXY = os.environ.get("DJANGO_BEHIND_PROXY") == "1"
if BEHIND_PROXY:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.humanize",
    "core",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "core.context_processors.site",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

# .env'de POSTGRES_DB varsa PostgreSQL, yoksa (ör. ilk kurulumda) tek dosyalık SQLite.
if os.environ.get("POSTGRES_DB"):
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": os.environ["POSTGRES_DB"],
            "USER": os.environ.get("POSTGRES_USER", "fivie"),
            "PASSWORD": os.environ.get("POSTGRES_PASSWORD", ""),
            "HOST": os.environ.get("POSTGRES_HOST", "127.0.0.1"),
            "PORT": os.environ.get("POSTGRES_PORT", "5432"),
            # Her istekte yeniden bağlanmasın
            "CONN_MAX_AGE": 60,
            "CONN_HEALTH_CHECKS": True,
        }
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
            # Toplu içe aktarma sürerken site de yazabilsin diye kilit bekleme süresi
            "OPTIONS": {"timeout": 30},
        }
    }

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# Site yalnız Türkçe (LocaleMiddleware yok): tarayıcı dili ne olursa olsun etiketler ve hatalar Türkçe
LANGUAGE_CODE = "tr"
TIME_ZONE = "Europe/Istanbul"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
# Kullanıcıların yüklediği dosyalar (profil fotoğrafları). Sunucuda nginx /media/ adresinden sunar.
MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"
DATA_UPLOAD_MAX_MEMORY_SIZE = 6 * 1024 * 1024

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Canlıda site birkaç işçi süreciyle çalışır; istek sınırları (giriş denemesi vb.) hepsinde ortak sayılsın diye
# önbellek dosyada tutulur. Geliştirirken bellekte.
if not DEBUG:
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.filebased.FileBasedCache",
                          "LOCATION": BASE_DIR / "cache" / "django"}}

# Giriş e-posta ile; e-postası olmayan eski hesaplar kullanıcı adıyla (ModelBackend) girmeye devam eder.
# ModelBackend listede kalmalı: açık oturumlar ve kayıttan sonraki otomatik giriş onu kullanıyor.
AUTHENTICATION_BACKENDS = ["core.backends.EmailBackend", "django.contrib.auth.backends.ModelBackend"]
LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "home"
LOGOUT_REDIRECT_URL = "home"

# Film/dizi verisi ve afişler için TMDB anahtarı (v3 API key veya v4 okuma token'ı)
TMDB_API_KEY = os.environ.get("TMDB_API_KEY", "")
TMDB_LANGUAGE = os.environ.get("TMDB_LANGUAGE", "tr-TR")
# TMDB kullanım koşulları: veriler en fazla 6 ay saklanabilir. `tmdb_import --refresh` bundan eski kayıtları tazeler.
TMDB_REFRESH_DAYS = int(os.environ.get("TMDB_REFRESH_DAYS", "150"))

# E-posta (şifre sıfırlama). .env'de EMAIL_HOST varsa SMTP ile gönderilir; yoksa e-postalar
# gönderilmez, proje klasöründeki gonderilen-epostalar/ klasörüne dosya olarak yazılır (geliştirirken bağlantıyı oradan aç).
if os.environ.get("EMAIL_HOST"):
    EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
    EMAIL_HOST = os.environ["EMAIL_HOST"]
    EMAIL_PORT = int(os.environ.get("EMAIL_PORT", "587"))
    EMAIL_HOST_USER = os.environ.get("EMAIL_HOST_USER", "")
    EMAIL_HOST_PASSWORD = os.environ.get("EMAIL_HOST_PASSWORD", "")
    EMAIL_USE_TLS = os.environ.get("EMAIL_USE_TLS", "1") == "1"
else:
    EMAIL_BACKEND = "django.core.mail.backends.filebased.EmailBackend"
    EMAIL_FILE_PATH = BASE_DIR / "gonderilen-epostalar"
DEFAULT_FROM_EMAIL = os.environ.get("DEFAULT_FROM_EMAIL", "fivie <noreply@fivie.local>")
PASSWORD_RESET_TIMEOUT = 60 * 60 * 2  # sıfırlama bağlantısı 2 saat geçerli

# Google ile giriş: Google Cloud Console'da "OAuth istemci kimliği" (Web uygulaması) oluşturulup buraya yazılır.
# Boşsa "Google ile devam et" düğmesi ayar yapılmadığını söyler.
GOOGLE_CLIENT_ID = os.environ.get("GOOGLE_CLIENT_ID", "")
GOOGLE_CLIENT_SECRET = os.environ.get("GOOGLE_CLIENT_SECRET", "")

# Hakkında sayfasında gösterilen iletişim adresi (telif / içerik kaldırma talepleri için)
CONTACT_EMAIL = os.environ.get("CONTACT_EMAIL", "")
# KVKK'da veri sorumlusu olarak yazılan ad (gerçek kişi ya da şirket adı). .env'de DATA_CONTROLLER=...
DATA_CONTROLLER = os.environ.get("DATA_CONTROLLER", "fivie")
