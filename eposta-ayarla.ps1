# fivie'nin e-posta gönderebilmesi için Gmail hesabını sunucuya tanımlar (kayıt kodu ve şifre sıfırlama e-postaları).
# Kullanım: proje klasöründe PowerShell aç ve  .\eposta-ayarla.ps1  yaz.
#
# Önce Gmail'de:
#   1. myaccount.google.com/security  ->  "2 Adımlı Doğrulama"yı aç
#   2. myaccount.google.com/apppasswords  ->  bir ad yaz (ör. fivie), "Oluştur"a bas
#   3. Çıkan 16 harflik şifreyi kopyala (normal Gmail şifren değil)
#
# Şifre yalnız bu pencerede yazılır; ekranda görünmez, bir yere kaydedilmez, doğrudan sunucudaki ayar dosyasına gider.
# Önce deneme e-postası gönderilir; gitmezse sunucudaki ayarlar hiç değişmez.
$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$OutputEncoding = New-Object System.Text.UTF8Encoding $false
$server = "root@45.143.11.107"

Write-Host ""
Write-Host "fivie e-posta ayarı" -ForegroundColor Magenta
Write-Host "-------------------"
$address = (Read-Host "Gmail adresi").Trim()
if ($address -notmatch '^[A-Za-z0-9._%+-]+@(gmail|googlemail)\.com$') { throw "Bu bir Gmail adresine benzemiyor: $address" }

$secure = Read-Host "Uygulama şifresi (16 harf, yazarken görünmez)" -AsSecureString
$bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
try { $password = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr) } finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr) }
$password = ($password -replace '\s', '').ToLower()
if ($password -notmatch '^[a-z]{16}$') { throw "Uygulama şifresi 16 harf olmalı (boşluklar önemli değil). Normal Gmail şifreni değil, uygulama şifresini yaz." }

# Sunucuda çalışacak komutlar (şifre komut satırında görünmesin diye standart girdiden gider)
$remote = @"
set -eo pipefail
cd /opt/fivie
umask 077
grep -vE '^(EMAIL_HOST|EMAIL_PORT|EMAIL_HOST_USER|EMAIL_HOST_PASSWORD|EMAIL_USE_TLS|DEFAULT_FROM_EMAIL)=' .env > .env.yeni || true
cat >> .env.yeni <<'AYAR'
EMAIL_HOST=smtp.gmail.com
EMAIL_PORT=587
EMAIL_HOST_USER=$address
EMAIL_HOST_PASSWORD=$password
EMAIL_USE_TLS=1
DEFAULT_FROM_EMAIL=fivie <$address>
AYAR
echo "Deneme e-postasi gonderiliyor..."
if ! out=`$(docker run --rm --network fivie --env-file .env.yeni fivie-web python -c "
import os, django
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()
from django.core.mail import send_mail
send_mail('fivie e-posta denemesi', 'Bu e-posta geldiyse fivie artik e-posta gonderebiliyor.', None, ['$address'])
" 2>&1); then
  echo "`$out" | tail -2
  rm -f .env.yeni
  echo "HATA: deneme e-postasi gonderilemedi. Sunucudaki ayarlar degismedi."
  exit 1
fi
mv .env.yeni .env
echo "Ayar kaydedildi, fivie yeniden baslatiliyor..."
docker rm -f fivie-web >/dev/null
docker run -d --name fivie-web --network fivie --restart unless-stopped --memory 512m \
  -p 127.0.0.1:8001:8000 --env-file /opt/fivie/.env \
  -v /opt/fivie/staticfiles:/app/staticfiles -v /opt/fivie/cache:/app/cache -v /opt/fivie/media:/app/media fivie-web >/dev/null
sleep 4
curl -s -o /dev/null -w "fivie: %{http_code}\n" -H "Host: 45.143.11.107" http://127.0.0.1:8001/
# son (PowerShell sona satir sonu ekler; bu satir onu zararsiz kilar)
"@
$remote = $remote -replace "`r`n", "`n"
$password = $null

# Sunucu tarafı: PowerShell'in başa koyabildiği görünmez BOM karakterini sil, sonra çalıştır
$remote | ssh $server "sed '1s/^\xEF\xBB\xBF//' | bash"
$ok = $LASTEXITCODE -eq 0
$remote = $null
if (-not $ok) {
    Write-Host ""
    Write-Host "Olmadı. Uygulama şifresini ve Gmail adresini kontrol et, 2 Adımlı Doğrulama açık olmalı." -ForegroundColor Red
    exit 1
}
Write-Host ""
Write-Host "Tamam! $address adresine bir deneme e-postası gitti, gelen kutuna bak." -ForegroundColor Green
