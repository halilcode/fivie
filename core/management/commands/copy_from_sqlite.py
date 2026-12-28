"""Eski SQLite veritabanındaki her şeyi (kullanıcılar, katalog, incelemeler, oturumlar…) şu anki veritabanına kopyalar.

PostgreSQL'e geçerken bir kez çalıştırılır:
    python manage.py migrate
    python manage.py copy_from_sqlite db.sqlite3

Hedefteki tablolar önce boşaltılır; kayıtlar aynı kimliklerle (pk) ve aynı tarihlerle aktarılır.
"""
from django.apps import apps
from django.core.management.base import BaseCommand, CommandError
from django.core.management.color import no_style
from django.db import connections, transaction

SOURCE = "eski_sqlite"
BATCH = 5000


def all_models():
    """Bütün modeller ve çoktan-çoğa ara tabloları (ör. yapım–tür)."""
    seen = []
    for model in apps.get_models(include_auto_created=True):
        if model._meta.proxy or not model._meta.managed:
            continue
        seen.append(model)
    return seen


class Command(BaseCommand):
    help = "SQLite dosyasındaki bütün veriyi şu anki veritabanına (PostgreSQL) kopyalar."

    def add_arguments(self, parser):
        parser.add_argument("sqlite_path", help="Kaynak SQLite dosyası, ör. db.sqlite3")

    def handle(self, sqlite_path, **opts):
        target = connections["default"]
        if target.vendor != "postgresql":
            raise CommandError("Hedef veritabanı PostgreSQL değil. .env dosyasında POSTGRES_DB ayarlı mı?")

        connections.settings[SOURCE] = connections.configure_settings({
            **connections.settings,
            SOURCE: {"ENGINE": "django.db.backends.sqlite3", "NAME": sqlite_path},
        })[SOURCE]

        models = all_models()
        tables = [m._meta.db_table for m in models]

        # auto_now / auto_now_add alanları toplu eklemede tarihi "şimdi" yapmasın: eski tarihler korunsun
        patched = []
        for m in models:
            for f in m._meta.concrete_fields:
                if getattr(f, "auto_now", False) or getattr(f, "auto_now_add", False):
                    patched.append((f, f.auto_now, f.auto_now_add))
                    f.auto_now = f.auto_now_add = False

        try:
            with transaction.atomic(using="default"):
                with target.cursor() as cur:
                    # migrate'in kendi oluşturduğu içerik türleri ve izinler dahil her şeyi boşalt
                    cur.execute("TRUNCATE {} RESTART IDENTITY CASCADE".format(
                        ", ".join(target.ops.quote_name(t) for t in tables)))
                    # Yabancı anahtar kontrolleri işlem sonunda yapılsın: tablolar herhangi bir sırada dolabilir
                    cur.execute("SET CONSTRAINTS ALL DEFERRED")

                for m in models:
                    copied = 0
                    rows = []
                    for obj in m._base_manager.using(SOURCE).order_by("pk").iterator(chunk_size=BATCH):
                        obj._state.adding, obj._state.db = True, "default"
                        rows.append(obj)
                        if len(rows) >= BATCH:
                            m._base_manager.using("default").bulk_create(rows)
                            copied += len(rows)
                            rows = []
                    if rows:
                        m._base_manager.using("default").bulk_create(rows)
                        copied += len(rows)
                    if copied:
                        self.stdout.write(f"{copied:>8}  {m._meta.db_table}")

                # Yeni kayıtların kimlikleri kaldığı yerden devam etsin
                with target.cursor() as cur:
                    for sql in target.ops.sequence_reset_sql(no_style(), models):
                        cur.execute(sql)
        finally:
            for f, auto_now, auto_now_add in patched:
                f.auto_now, f.auto_now_add = auto_now, auto_now_add

        # Doğrulama: her tabloda kayıt sayıları aynı mı?
        wrong = []
        for m in models:
            a = m._base_manager.using(SOURCE).count()
            b = m._base_manager.using("default").count()
            if a != b:
                wrong.append(f"{m._meta.db_table}: SQLite {a}, PostgreSQL {b}")
        if wrong:
            raise CommandError("Sayılar tutmuyor:\n" + "\n".join(wrong))
        self.stdout.write(self.style.SUCCESS(f"Tamam: {len(models)} tablonun hepsinde kayıt sayıları aynı."))
