"""TMDB'den film ve dizileri toplu içe aktarır.

Örnekler:
  python manage.py tmdb_import                            # en popüler + en iyi + trend + vizyondakiler (TMDB'nin izin verdiği en fazla sayfa)
  python manage.py tmdb_import --by-year                  # ardından: her yılın en çok oy alan film ve dizileri (derin katalog)
  python manage.py tmdb_import --by-year --min-votes 5    # daha da geniş (daha az bilinen yapımlar dahil)
  python manage.py tmdb_import --details                  # ayrıntısı eksik tüm yapımları tamamla (popülerden başlayarak)
  python manage.py tmdb_import --title "Kış Uykusu"        # tek yapım
  python manage.py tmdb_import --all                      # hepsi sırayla: popüler -> yıl yıl derin tarama -> ayrıntılar
  python manage.py tmdb_import --refresh                  # TMDB_REFRESH_DAYS (150) günden eski verileri tazele
  python manage.py tmdb_import --anime                    # Japon animeleri (dizi + film), en az 3 oy alanlar
  python manage.py tmdb_import --anime --min-votes 1      # daha az bilinen animeler dahil

TMDB koşulları, TMDB'den alınan verinin 6 aydan uzun saklanmasını yasaklar. --refresh komutunu düzenli
(ör. haftada bir) çalıştırın: eski kayıtlar yeniden çekilir, TMDB'den silinmiş ve sitede kullanılmayan yapımlar kaldırılır.

Ayrıntılar (yönetmen, oyuncular, süre, sezon) --details olmadan da yapım sayfası ilk açıldığında otomatik tamamlanır.
"""

import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Exists, OuterRef, Q
from django.utils import timezone

from core import tmdb
from core.models import Credit, Person, Title


class Command(BaseCommand):
    help = "TMDB'den film ve dizi verisi (afişlerle birlikte) içe aktarır."

    def add_arguments(self, parser):
        parser.add_argument("--sources", nargs="*", choices=sorted(tmdb.SOURCES),
                            default=["popular", "top_rated", "trending", "now"])
        parser.add_argument("--pages", type=int, default=500, help="Liste başına en fazla sayfa (1 sayfa = 20 yapım, TMDB sınırı 500)")
        parser.add_argument("--by-votes", action="store_true",
                            help="Oy kademeleriyle derin içe aktarma: en çok oy alandan aza doğru")
        parser.add_argument("--target", type=int, default=None, help="Katalog bu sayıya ulaşınca dur (ör. 50000)")
        parser.add_argument("--by-year", action="store_true", help="Yıl yıl derin tarama yap")
        parser.add_argument("--min-votes", type=int, default=None,
                            help="En az oy sayısı: derin taramada varsayılan 20, --anime ile 3 (düşürdükçe katalog büyür)")
        parser.add_argument("--anime", action="store_true", help="Japon animelerini (dizi ve film) içe aktar")
        parser.add_argument("--from-year", type=int, default=1920)
        parser.add_argument("--to-year", type=int, default=None)
        parser.add_argument("--details", action="store_true", help="Ayrıntısı eksik yapımları tamamla")
        parser.add_argument("--all", action="store_true", help="Listeler + yıl yıl tarama + ayrıntılar")
        parser.add_argument("--refresh", action="store_true",
                            help="Son güncellemesi --older-than günden eski (ya da hiç ayrıntısı çekilmemiş) yapımları tazele")
        parser.add_argument("--older-than", type=int, default=settings.TMDB_REFRESH_DAYS,
                            help="--refresh için gün sınırı (varsayılan TMDB_REFRESH_DAYS, 150)")
        parser.add_argument("--credits", action="store_true",
                            help="Yönetmen/oyuncu kişi kimlikleri henüz kaydedilmemiş yapımların ayrıntılarını yeniden çek")
        parser.add_argument("--series-runtime", action="store_true",
                            help="Bölüm süresi eksik dizilerin ayrıntılarını yeniden çek")
        parser.add_argument("--workers", type=int, default=8, help="Eşzamanlı istek sayısı")
        parser.add_argument("--title", help="Tek bir yapımı TMDB'de ara ve en iyi eşleşmeyi ekle")
        parser.add_argument("--only-match", action="store_true", help="Yalnızca mevcut yapımları TMDB ile eşleştir")

    def handle(self, *args, **o):
        if not tmdb.enabled():
            raise CommandError("TMDB_API_KEY tanımlı değil. Proje kökündeki .env dosyasına TMDB_API_KEY=... satırını ekleyin.")
        self.workers = max(1, min(o["workers"], 16))
        self.started = time.monotonic()
        try:
            if o["title"]:
                return self.import_one(o["title"])
            self.match_existing()
            # Eşleşmemiş kayıt kaldıysa listelerde ad ile eşleştirmeye devam et, yoksa hız için atla
            self.need_match = Title.objects.filter(tmdb_id__isnull=True).exists()
            if o["only_match"]:
                return
            if o["refresh"]:
                return self.refresh(o["older_than"])
            if o["credits"]:
                has = Credit.objects.filter(title=OuterRef("pk"))
                qs = Title.objects.filter(tmdb_id__isnull=False).exclude(Exists(has))
                self.import_details(qs, label="kişiler")
                return self.log(f"Bitti. {Person.objects.count():,} kişi, {Credit.objects.count():,} kayıt.")
            if o["series_runtime"]:
                qs = Title.objects.filter(kind=Title.SERIES, tmdb_id__isnull=False, runtime__isnull=True)
                self.import_details(qs, label="bölüm süreleri")
                left = qs.count()
                return self.log(f"Bitti. {left:,} dizinin bölüm süresi TMDB'de de yok.")
            self.target = o["target"]
            if o["anime"]:
                return self.import_anime(3 if o["min_votes"] is None else o["min_votes"])
            only_details = o["details"] and not o["all"] and not o["by_year"] and not o["by_votes"]
            if not only_details and not self.reached():
                self.import_lists(o["sources"], max(1, min(o["pages"], 500)))
            if o["by_votes"] and not self.reached():
                self.import_by_votes()
            if (o["by_year"] or o["all"]) and not self.reached():
                self.import_by_year(o["from_year"], o["to_year"] or tmdb.current_year(),
                                    20 if o["min_votes"] is None else o["min_votes"])
            if o["details"] or o["all"]:
                self.import_details()
        except tmdb.TMDBError as e:
            raise CommandError(str(e))
        self.log(self.style.SUCCESS(f"Bitti. Katalogda toplam {Title.objects.count():,} yapım var."))

    # ------------------------------------------------------------------

    def reached(self):
        return bool(self.target) and Title.objects.count() >= self.target

    def import_by_votes(self):
        self.log(f"Oy kademeleriyle içe aktarma{f' (hedef {self.target:,})' if self.target else ''}…")
        for lo, hi in tmdb.VOTE_TIERS:
            label = f"{lo:,}+ oy" if hi is None else f"{lo:,}–{hi:,} oy"
            for kind in (Title.FILM, Title.SERIES):
                before = Title.objects.count()
                for path, params in tmdb.vote_tier_specs(kind, lo, hi):
                    for items in tmdb.fetch_list(kind, path, params, 500, self.workers):
                        self.save_page(items)
                        if self.reached():
                            break
                    if self.reached():
                        break
                self.log(f"{label} / {Title(kind=kind).get_kind_display().lower()}: "
                         f"+{Title.objects.count() - before:,} yeni (toplam {Title.objects.count():,})")
                if self.reached():
                    self.log(self.style.SUCCESS(f"Hedefe ulaşıldı: {Title.objects.count():,} yapım."))
                    return

    def import_anime(self, min_votes):
        """Animasyon türünde, Japonca yapımlar: önce diziler, en çok oy alandan aza doğru."""
        self.log(f"Animeler içe aktarılıyor (en az {min_votes} oy)…")
        for kind in (Title.SERIES, Title.FILM):
            before, n = Title.objects.count(), 0
            for path, params in tmdb.vote_tier_specs(kind, max(min_votes, 0), None, extra=tmdb.ANIME_FILTER):
                for items in tmdb.fetch_list(kind, path, params, 500, self.workers):
                    n += self.save_page(items)
            self.log(f"anime / {Title(kind=kind).get_kind_display().lower()}: {n:,} işlendi, "
                     f"+{Title.objects.count() - before:,} yeni")
        # Türkçe adı olmayanlar Japonca adla geldi: ayrıntıları (İngilizce ad, özet, ekip) şimdi çek
        unreadable = Title.objects.filter(is_anime=True, tmdb_id__isnull=False).exclude(name__regex=r"[A-Za-z]")
        self.import_details(unreadable, label="okunur adlar")
        self.log(self.style.SUCCESS(f"Bitti. Katalogda {Title.objects.filter(is_anime=True).count():,} anime var "
                                    f"(toplam {Title.objects.count():,} yapım)."))

    def log(self, msg):
        m, s = divmod(int(time.monotonic() - self.started), 60)
        self.stdout.write(f"[{m:02d}:{s:02d}] {msg}")
        self.stdout.flush()

    def save_page(self, items):
        """Bir sayfadaki yapımları tek işlemde yazar (SQLite'ta çok daha hızlı)."""
        with transaction.atomic():
            for kind, tmdb_id, data in items:
                tmdb.upsert(kind, tmdb_id, data, match=self.need_match)
        return len(items)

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
        self.log(f"TMDB kimliği olmayan {len(pending)} yapım eşleştiriliyor…")
        matched = 0
        for t in pending:
            try:
                if tmdb.match_existing(t):
                    matched += 1
            except tmdb.TMDBNotFound:
                pass
        self.log(f"{matched}/{len(pending)} yapım eşleşti.")

    def import_lists(self, sources, pages):
        for source in sources:
            for kind, path, params in tmdb.SOURCES[source]:
                if self.reached():
                    return
                before, n = Title.objects.count(), 0
                for items in tmdb.fetch_list(kind, path, params, pages, self.workers):
                    n += self.save_page(items)
                    if self.reached():
                        break
                self.log(f"{source} / {Title(kind=kind).get_kind_display().lower()}: {n} işlendi, "
                         f"+{Title.objects.count() - before} yeni (toplam {Title.objects.count():,})")

    def import_by_year(self, from_year, to_year, min_votes):
        self.log(f"Yıl yıl derin tarama: {to_year} → {from_year}, en az {min_votes} oy")
        for year, kind, path, params in tmdb.year_specs(from_year, to_year, min_votes):
            before, n = Title.objects.count(), 0
            for items in tmdb.fetch_list(kind, path, params, 500, self.workers):
                n += self.save_page(items)
            if kind == Title.SERIES:  # her yılın sonunda bir satır
                self.log(f"{year}: toplam {Title.objects.count():,} yapım")

    def import_details(self, queryset=None, label="ayrıntılar"):
        """Ayrıntıları çeker. Döndürür: TMDB'de artık bulunmayan (kind, tmdb_id) listesi."""
        if queryset is None:
            queryset = Title.objects.filter(tmdb_id__isnull=False, tmdb_synced_at__isnull=True)
        # En popülerden başla: insanların en çok açacağı sayfalar önce tamamlansın
        todo = list(queryset.order_by("-popularity").values_list("kind", "tmdb_id"))
        self.log(f"{len(todo):,} yapımın ayrıntıları çekiliyor ({self.workers} eşzamanlı)…")
        done = failed = 0
        missing = []
        chunk = 400
        for i in range(0, len(todo), chunk):
            part = todo[i:i + chunk]
            with ThreadPoolExecutor(max_workers=self.workers) as pool:
                futures = {pool.submit(tmdb.fetch_detail, k, t): (k, t) for k, t in part}
                results = []
                for fut in as_completed(futures):
                    try:
                        results.append((*futures[fut], fut.result()))
                    except tmdb.TMDBNotFound:
                        missing.append(futures[fut])
                    except tmdb.TMDBError:
                        failed += 1
            with transaction.atomic():
                for kind, tmdb_id, data in results:
                    tmdb.upsert(kind, tmdb_id, data, full=True, match=False)
                    done += 1
            self.log(f"{label}: {done + failed + len(missing):,}/{len(todo):,} "
                     f"({failed} başarısız, {len(missing)} TMDB'de yok)")
        return missing

    def refresh(self, days):
        cutoff = timezone.now() - timedelta(days=days)
        stale = Title.objects.filter(tmdb_id__isnull=False).filter(
            Q(tmdb_synced_at__isnull=True) | Q(tmdb_synced_at__lt=cutoff))
        self.log(f"{days} günden eski TMDB verileri tazeleniyor…")
        missing = self.import_details(stale, label="tazeleme")
        if not missing:
            return
        # TMDB'den silinmiş yapımlar: kimse kullanmıyorsa kaldır, kullanılıyorsa yöneticiye bildir
        removed = kept = 0
        for kind, tmdb_id in missing:
            t = Title.objects.filter(kind=kind, tmdb_id=tmdb_id).first()
            if t is None:
                continue
            if tmdb.in_use(t):
                kept += 1
                self.log(self.style.WARNING(f"TMDB'de yok ama sitede kullanılıyor: {t} (#{t.pk}). Yönetim panelinden kontrol edin."))
            else:
                t.delete()
                removed += 1
        self.log(f"TMDB'den silinmiş {removed} yapım kaldırıldı, {kept} yapım kullanımda olduğu için bırakıldı.")
