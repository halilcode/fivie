#!/bin/bash
# Sunucuda çalışır (deploy.ps1 çağırır): yeni kodu açar, veritabanını yedekler, imajı yeniden kurar, fivie'yi yeniden başlatır.
# Yalnız fivie'nin klasörüne ve container'larına (fivie-web, fivie-db) dokunur.
set -euo pipefail
cd /opt/fivie
PKG=/tmp/fivie-deploy.tgz

echo "== Yedek"
mkdir -p yedek
docker exec fivie-db pg_dump -U fivie -d fivie -Fc > "yedek/fivie-$(date +%Y%m%d-%H%M%S).dump"
ls -1t yedek/*.dump | tail -n +8 | xargs -r rm --   # son 7 yedek kalsın
mkdir -p media   # profil fotoğrafları (container'a bağlanır, nginx /media/ adresinden sunar)
tar -czf "yedek/media-$(date +%Y%m%d-%H%M%S).tgz" media
ls -1t yedek/media-*.tgz | tail -n +8 | xargs -r rm --

echo "== Kod"
rm -rf config core
tar -xzf "$PKG" -C /opt/fivie
rm -f "$PKG"

echo "== İmaj"
docker build -q -t fivie-web . >/dev/null

RUN="docker run --rm --network fivie --env-file /opt/fivie/.env -v /opt/fivie/staticfiles:/app/staticfiles -v /opt/fivie/cache:/app/cache -v /opt/fivie/media:/app/media fivie-web"
$RUN python manage.py migrate --noinput | tail -3
$RUN python manage.py collectstatic --noinput | tail -1

echo "== Yeniden başlat"
docker rm -f fivie-web >/dev/null 2>&1 || true
docker run -d --name fivie-web --network fivie --restart unless-stopped --memory 512m \
  -p 127.0.0.1:8001:8000 --env-file /opt/fivie/.env \
  -v /opt/fivie/staticfiles:/app/staticfiles -v /opt/fivie/cache:/app/cache -v /opt/fivie/media:/app/media fivie-web >/dev/null
docker image prune -f --filter label=app=fivie >/dev/null   # yalnız fivie'nin eski imajları
sleep 4
curl -s -o /dev/null -w "fivie: %{http_code}\n" -H "Host: 45.143.11.107" http://127.0.0.1:8001/
