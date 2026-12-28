# fivie'deki değişiklikleri sunucuya gönderir (https://fivie.acusmashorpass.com).
# Kullanım: proje klasöründe PowerShell aç ve  .\deploy.ps1  yaz.
# Önce veritabanının yedeğini alır; site birkaç saniye kapanıp açılır. Arkadaşın sitesine dokunmaz.
$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$tar = Join-Path $env:SystemRoot "System32\tar.exe"  # Windows'un kendi tar'ı (Git Bash'inki C: yolunu anlamıyor)
Set-Location $PSScriptRoot
$server = "root@45.143.11.107"
$pkg = Join-Path $env:TEMP "fivie-deploy.tgz"

Write-Host "Paketleniyor..."
& $tar --exclude=.venv --exclude=.git --exclude=.claude --exclude=.env --exclude=cache --exclude=staticfiles --exclude=media `
    --exclude=db.sqlite3 --exclude=gonderilen-epostalar --exclude=__pycache__ --exclude=*.pyc -czf $pkg .
if ($LASTEXITCODE -ne 0) { throw "Paketleme başarısız" }

Write-Host "Sunucuya gönderiliyor..."
scp -q $pkg "${server}:/tmp/fivie-deploy.tgz"
if ($LASTEXITCODE -ne 0) { throw "Gönderme başarısız" }
scp -q deploy/guncelle.sh "${server}:/tmp/fivie-guncelle.sh"
if ($LASTEXITCODE -ne 0) { throw "Gönderme başarısız" }
Remove-Item $pkg

ssh $server "bash /tmp/fivie-guncelle.sh; rc=`$?; rm -f /tmp/fivie-guncelle.sh; exit `$rc"
if ($LASTEXITCODE -ne 0) { throw "Sunucuda güncelleme başarısız" }
Write-Host "Tamam: https://fivie.acusmashorpass.com"
