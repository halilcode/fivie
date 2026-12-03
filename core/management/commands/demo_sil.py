"""`seed` komutunun oluşturduğu örnek kullanıcıları ve onların tüm içeriğini siler.

Site herkese açılmadan önce çalıştırılmalı: örnek incelemeler gerçek kişilere aitmiş gibi görünmemeli.

  python manage.py demo_sil          # neyin silineceğini gösterir, hiçbir şey silmez
  python manage.py demo_sil --onay   # siler

Güvenlik: yalnızca seed listesindeki ve giriş yapılamayan (şifresiz) hesaplar silinir; aynı adla kayıt olmuş
gerçek bir kullanıcıya dokunulmaz. Yapımlar (filmler/diziler) silinmez.
"""

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db import transaction

from core.models import Comment, Follow, ListLike, Review, ReviewLike, TitleState, UserList

from .seed import USERS


class Command(BaseCommand):
    help = "Örnek (demo) kullanıcıları ve içeriklerini siler."

    def add_arguments(self, parser):
        parser.add_argument("--onay", action="store_true", help="Gerçekten sil")

    def handle(self, *args, **o):
        names = [u[0] for u in USERS]
        users = [u for u in get_user_model().objects.filter(username__in=names) if not u.has_usable_password()]
        if not users:
            self.stdout.write("Silinecek örnek kullanıcı yok.")
            return

        counts = {
            "kullanıcı": len(users),
            "puan/izleme kaydı": TitleState.objects.filter(user__in=users).count(),
            "inceleme/günlük": Review.objects.filter(user__in=users).count(),
            "liste": UserList.objects.filter(user__in=users).count(),
            "yorum": Comment.objects.filter(user__in=users).count(),
            "beğeni": ReviewLike.objects.filter(user__in=users).count() + ListLike.objects.filter(user__in=users).count(),
            "takip": Follow.objects.filter(follower__in=users).count() + Follow.objects.filter(following__in=users).count(),
        }
        summary = ", ".join(f"{n} {label}" for label, n in counts.items())
        self.stdout.write(f"Örnek hesaplar: {', '.join('@' + u.username for u in users)}")
        self.stdout.write(f"Silinecekler: {summary}")
        self.stdout.write("Not: Gerçek kullanıcıların örnek incelemelere yazdığı yorum ve beğeniler de silinir.")

        if not o["onay"]:
            self.stdout.write(self.style.WARNING("Hiçbir şey silinmedi. Silmek için: python manage.py demo_sil --onay"))
            return
        with transaction.atomic():
            for u in users:
                u.delete()  # profil, puanlar, incelemeler, listeler, yorumlar, beğeniler, takipler CASCADE ile gider
        self.stdout.write(self.style.SUCCESS(f"Silindi: {summary}."))
