# fivie'yi ngrok ile arkadaşına açmak için ayrı bir sunucu başlatır (port 8001).
# Hata sayfaları gizli (DEBUG kapalı), yalnız ngrok adreslerine izin verir, oturumlar için rastgele bir anahtar kullanır.
# Kullanım: önce bu dosyayı çalıştır, sonra başka bir pencerede:  ngrok http 8001
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$env:DJANGO_DEBUG = "0"
$env:DJANGO_ALLOWED_HOSTS = "localhost,127.0.0.1,.ngrok-free.app,.ngrok-free.dev,.ngrok.app,.ngrok.io"
$env:DJANGO_CSRF_TRUSTED_ORIGINS = "https://*.ngrok-free.app,https://*.ngrok-free.dev,https://*.ngrok.app,https://*.ngrok.io"
# Her başlatmada yeni anahtar: koddaki geliştirme anahtarı dışarıya açılmasın
$env:DJANGO_SECRET_KEY = & .\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(50))"
$env:DJANGO_BEHIND_PROXY = "1"
$env:PYTHONIOENCODING = "utf-8"

# --insecure: DEBUG kapalıyken de CSS/JS dosyalarını sunar (yalnız bu deneme için)
& .\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8001 --insecure --noreload
