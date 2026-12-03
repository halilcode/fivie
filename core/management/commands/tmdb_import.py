"""TMDB'den film ve dizileri toplu içe aktarır.

Örnekler:
  python manage.py tmdb_import                                  # varsayılan: popüler, en iyi, trend, Türk yapımları (10'ar sayfa)
  python manage.py tmdb_import --sources popular top_rated --pages 50
  python manage.py tmdb_import --details                        # yönetmen, oyuncu, süre gibi ayrıntıları da hemen çek
  python manage.py tmdb_import --title "Kış Uykusu"              # tek bir yapımı arayıp ekle
  python manage.py tmdb_import --only-match                     # yalnızca TMDB kimliği olmayan mevcut yapımları eşleştir

Not: Her liste sayfası 20 yapım getirir. --details olmadan ayrıntılar, yapım sayfası ilk açıldığında otomatik tamamlanır.
"""

from concurrent.futures import ThreadPoolExecutor, as_completed

from django.core.management.base import BaseCommand, CommandError

from core import tmdb
from core.models import Title


class Command(BaseCommand):
    help = "TMDB'den film ve dizi verisi (afişlerle birlikte) içe aktarır."

    def add_arguments(self, parser):
        parser.add_argument("--sources", nargs="+", choices=sorted(tmdb.SOURCES),
                            default=["popular", "top_rated", "trending", "turkish"])
        parser.add_argument("--pages", type=int, default=10, help="Kaynak başına sayfa (1 sayfa = 20 yapım, en fazla 500)")
        parser.add_argument("--details", action="store_true", help="Her yapımın ayrıntılarını da çek (daha yavaş)")
        parser.add_argument("--workers", type=int, default=8, help="Ayrıntı çekerken eşzamanlı istek sayısı")
        parser.add_argument("--title", help="Tek bir yapımı TMDB'de ara ve en iyi eşleşmeyi ekle")
        parser.add_argument("--only-match", action="store_true", help="Yalnızca mevcut yapımları TMDB ile eşleştir")

    def handle(self, *args, sources, pages, details, workers, title, only_match, **options):
        if not tmdb.enabled():
            raise CommandError("TMDB_API_KEY tanımlı değil. Proje kökündeki .env dosyasına TMDB_API_KEY=... satırını ekleyin.")
        try:
            if title:
                return self.import_one(title)
            self.match_existing()
            if not only_match:
                self.import_sources(sources, max(1, min(pages, 500)), details, workers)
        except tmdb.TMDBError as e:
            raise CommandError(str(e))

    # ------------------------------------------------------------------

    def import_one(self, query):
        results = tmdb.search(query, limit=5)
        if not results:
            raise CommandError(f"“{query}” için TMDB'de sonuç yok.")
        r = results[0]
        t = tmdb.import_title(r["kind"], r["tmdb_id"])
        self.stdout.write(self.style.SUCCESS(f"Eklendi: {t} [{t.get_kind_display()}]"))

    def match_existing(self):
        pending = list(Title.objects.filter(tmdb_id__isnull=True))
        if not pending:
            return
        self.stdout.write(f"TMDB kimliği olmayan {len(pending)} yapım eşleştiriliyor…")
        matched = 0
        for t in pending:
            try:
                if tmdb.match_existing(t):
                    matched += 1
                else:
                    self.stdout.write(self.style.WARNING(f"  eşleşmedi: {t}"))
            except tmdb.TMDBNotFound:
                self.stdout.write(self.style.WARNING(f"  bulunamadı: {t}"))
        self.stdout.write(self.style.SUCCESS(f"{matched}/{len(pending)} yapım eşleşti ve afişi eklendi."))

    def import_sources(self, sources, pages, details, workers):
        seen, created = set(), 0
        before = Title.objects.count()
        for source in sources:
            self.stdout.write(f"→ {source} ({pages} sayfa)…")
            for kind, tmdb_id, data in tmdb.iter_source(source, pages):
                if (kind, tmdb_id) in seen:
                    continue
                seen.add((kind, tmdb_id))
                tmdb.upsert(kind, tmdb_id, data)
                if len(seen) % 200 == 0:
                    self.stdout.write(f"   {len(seen)} yapım işlendi")
        created = Title.objects.count() - before
        self.stdout.write(self.style.SUCCESS(f"{len(seen)} yapım işlendi, {created} yeni yapım eklendi."))

        if details:
            todo = list(Title.objects.filter(tmdb_id__isnull=False, tmdb_synced_at__isnull=True).values_list("kind", "tmdb_id"))
            self.stdout.write(f"{len(todo)} yapımın ayrıntıları çekiliyor ({workers} eşzamanlı)…")
            done = failed = 0
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futures = {pool.submit(tmdb.fetch_detail, k, i): (k, i) for k, i in todo}
                for fut in as_completed(futures):
                    kind, tmdb_id = futures[fut]
                    try:
                        tmdb.upsert(kind, tmdb_id, fut.result(), full=True)  # DB yazımı ana thread'de
                        done += 1
                    except tmdb.TMDBError:
                        failed += 1
                    if (done + failed) % 200 == 0:
                        self.stdout.write(f"   {done + failed}/{len(todo)}")
            self.stdout.write(self.style.SUCCESS(f"Ayrıntılar tamam: {done} başarılı, {failed} başarısız."))
