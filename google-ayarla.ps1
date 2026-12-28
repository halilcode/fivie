# fivie'de "Google ile devam et" girişini açar: Google Cloud'da oluşturduğun istemci kimliğini ve gizli anahtarı sunucuya yazar.
# Kullanım: proje klasöründe PowerShell aç ve şunu yaz:
#   powershell -ExecutionPolicy Bypass -File .\google-ayarla.ps1
#
# Gizli anahtar yalnız bu pencerede yazılır; ekranda görünmez, bir yere kaydedilmez, doğrudan sunucudaki ayar dosyasına gider.
# Önce anahtarlar Google'a sorularak denenir; yanlışsa sunucudaki ayarlar hiç değişmez.
$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$OutputEncoding = New-Object System.Text.UTF8Encoding $false
$server = "root@45.143.11.107"
$site = "https://fivie.acusmashorpass.com"

Write-Host ""
Write-Host "fivie Google ile giriş ayarı" -ForegroundColor Magenta
Write-Host "----------------------------"
$clientId = (Read-Host "İstemci kimliği (Client ID)").Trim()
if ($clientId -notmatch '^[0-9]+-[a-z0-9]+\.apps\.googleusercontent\.com$') {
    throw "Bu bir Google istemci kimliğine benzemiyor. ...apps.googleusercontent.com ile biten değeri yapıştır."
}

$secure = Read-Host "İstemci gizli anahtarı (Client secret, yazarken görünmez)" -AsSecureString
$bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
try { $secret = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr) } finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr) }
$secret = $secret.Trim()
if ($secret -notmatch '^[A-Za-z0-9_-]{20,}$') { throw "Gizli anahtar beklenen biçimde değil (genelde GOCSPX- ile başlar). Yeniden kopyalayıp dene." }

# Sunucuda çalışacak komutlar (gizli anahtar komut satırında görünmesin diye standart girdiden gider)
$remote = @"
set -eo pipefail
cd /opt/fivie
umask 077
grep -vE '^(GOOGLE_CLIENT_ID|GOOGLE_CLIENT_SECRET)=' .env > .env.yeni || true
cat >> .env.yeni <<'AYAR'
GOOGLE_CLIENT_ID=$clientId
GOOGLE_CLIENT_SECRET=$secret
AYAR
echo "Anahtarlar Google'a soruluyor..."
# Sahte bir kodla belirteç istenir: anahtarlar doğruysa Google "invalid_grant", yanlışsa "invalid_client" der.
if ! out=`$(docker run --rm --network fivie --env-file .env.yeni fivie-web python -c "
import json, os, urllib.error, urllib.parse, urllib.request
data = urllib.parse.urlencode({'grant_type': 'authorization_code', 'code': 'deneme', 'redirect_uri': '$site/giris/google/geri/',
    'client_id': os.environ['GOOGLE_CLIENT_ID'], 'client_secret': os.environ['GOOGLE_CLIENT_SECRET']}).encode()
try:
    urllib.request.urlopen('https://oauth2.googleapis.com/token', data, timeout=15)
    raise SystemExit('beklenmeyen yanit')
except urllib.error.HTTPError as e:
    err = json.load(e).get('error')
    if err != 'invalid_grant':
        raise SystemExit('Google cevabi: ' + str(err))
print('anahtarlar dogru')
" 2>&1); then
  echo "`$out" | tail -2
  rm -f .env.yeni
  echo "HATA: Google bu anahtarlari kabul etmedi. Sunucudaki ayarlar degismedi."
  exit 1
fi
echo "`$out" | tail -1
mv .env.yeni .env
echo "Ayar kaydedildi, fivie yeniden baslatiliyor..."
docker rm -f fivie-web >/dev/null
docker run -d --name fivie-web --network fivie --restart unless-stopped --memory 512m \
  -p 127.0.0.1:8001:8000 --env-file /opt/fivie/.env \
  -v /opt/fivie/staticfiles:/app/staticfiles -v /opt/fivie/cache:/app/cache -v /opt/fivie/media:/app/media fivie-web >/dev/null
sleep 4
curl -s -o /dev/null -w "fivie: %{http_code}\n" -H "Host: fivie.acusmashorpass.com" -H "X-Forwarded-Proto: https" http://127.0.0.1:8001/
# son (PowerShell sona satir sonu ekler; bu satir onu zararsiz kilar)
"@
$remote = $remote -replace "`r`n", "`n"
$secret = $null

# Sunucu tarafı: PowerShell'in başa koyabildiği görünmez BOM karakterini sil, sonra çalıştır
$remote | ssh $server "sed '1s/^\xEF\xBB\xBF//' | bash"
$ok = $LASTEXITCODE -eq 0
$remote = $null
if (-not $ok) {
    Write-Host ""
    Write-Host "Olmadı. İstemci kimliğini ve gizli anahtarı Google Cloud'dan yeniden kopyalayıp dene." -ForegroundColor Red
    exit 1
}
Write-Host ""
Write-Host "Tamam! $site/giris/ sayfasında 'Google ile devam et' artık çalışıyor." -ForegroundColor Green
