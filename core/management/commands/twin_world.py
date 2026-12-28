"""İzleme İkizi animasyonunun dünya verisini üretir: core/static/core/twin-world.js

Küre, eşit aralıklı (Fibonacci) noktalardan oluşur; dosyada yalnız hangi noktaların kara olduğu
bit bit tutulur, tarayıcı noktaların yerini aynı formülle yeniden hesaplar. Kıyı çizgileri
core/twin_geo.py dosyasındadır; orası değişince bu komutu yeniden çalıştırın:

    python manage.py twin_world
"""
import base64
import json
import math
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand

from core import twin_geo
from core.twin import PROVINCES

POINTS = 16000
GOLDEN = math.pi * (3 - math.sqrt(5))


def fibonacci(i, n=POINTS):
    """i. noktanın (enlem, boylam) derecesi; twin.js'teki formülün aynısı."""
    y = 1 - (i + 0.5) * 2 / n
    r = math.sqrt(1 - y * y)
    t = i * GOLDEN
    return math.degrees(math.asin(y)), math.degrees(math.atan2(math.sin(t) * r, math.cos(t) * r))


def _box(ring):
    xs, ys = [p[0] for p in ring], [p[1] for p in ring]
    return min(xs), max(xs), min(ys), max(ys)


def _inside(x, y, ring):
    hit = False
    j = len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i]
        xj, yj = ring[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            hit = not hit
        j = i
    return hit


class Shapes:
    def __init__(self, rings):
        self.rings = [(ring, _box(ring)) for ring in rings]

    def contains(self, lon, lat):
        for ring, (x0, x1, y0, y1) in self.rings:
            if not y0 <= lat <= y1:
                continue
            # 180. boylamı aşan halkalar (Çukotka) 180'den büyük boylamla yazılı
            for x in (lon, lon + 360):
                if x0 <= x <= x1 and _inside(x, lat, ring):
                    return True
        return False


class Command(BaseCommand):
    help = "İzleme İkizi animasyonu için dünya noktalarını ve Türkiye çizimini üretir."

    def handle(self, *args, **options):
        land, water, turkey = Shapes(twin_geo.LAND), Shapes(twin_geo.WATER), Shapes(twin_geo.TURKEY)
        bits = bytearray((POINTS + 7) // 8)
        tr, count = [], 0
        for i in range(POINTS):
            lat, lon = fibonacci(i)
            if turkey.contains(lon, lat):
                tr.append(i)
            elif not land.contains(lon, lat) or water.contains(lon, lat):
                continue
            bits[i >> 3] |= 1 << (i & 7)
            count += 1

        def ring(points):
            return [[round(x, 2), round(y, 2)] for x, y in points]

        data = {
            "n": POINTS,
            "land": base64.b64encode(bytes(bits)).decode(),
            "tr": tr,
            "turkey": [ring(r) for r in twin_geo.TURKEY],
            "lakes": [ring(r) for r in twin_geo.TURKEY_LAKES],
            "cities": [[name, lat, lon] for name, lat, lon, _ in PROVINCES],
        }
        out = Path(settings.BASE_DIR) / "core" / "static" / "core" / "twin-world.js"
        out.write_text(
            "/* python manage.py twin_world ile üretildi, elle değiştirmeyin. */\n"
            f"window.TWIN_WORLD = {json.dumps(data, ensure_ascii=False, separators=(',', ':'))};\n",
            encoding="utf-8",
        )
        self.stdout.write(f"{count} kara noktası ({len(tr)} Türkiye), {out.stat().st_size // 1024} KB: {out}")
