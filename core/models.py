import hashlib

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Avg, Count, OuterRef, Subquery
from django.urls import reverse
from django.utils.text import slugify

User = settings.AUTH_USER_MODEL

TR_MAP = str.maketrans("ıİşŞğĞüÜöÖçÇ", "iIsSgGuUoOcC")


def tr_normalize(value: str) -> str:
    """Arama için: Türkçe karakterleri sadeleştirip küçük harfe çevirir (Şahsiyet -> sahsiyet)."""
    return str(value or "").translate(TR_MAP).lower()


def tr_slugify(value: str) -> str:
    """Türkçe karakterleri kaybetmeden ASCII slug üretir (ı -> i gibi)."""
    return slugify(str(value).translate(TR_MAP))


# Puanlar 1–10 arası tam sayı olarak saklanır: 1 = yarım yıldız, 10 = 5 yıldız.
rating_validators = [MinValueValidator(1), MaxValueValidator(10)]


class Genre(models.Model):
    name = models.CharField("ad", max_length=50, unique=True)
    slug = models.SlugField(unique=True)

    class Meta:
        ordering = ["name"]
        verbose_name = "tür"
        verbose_name_plural = "türler"

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = tr_slugify(self.name)
        super().save(*args, **kwargs)


class TitleQuerySet(models.QuerySet):
    def with_stats(self):
        """Ortalama puan ve puan sayısını alt sorguyla ekler (başka join'lerle çarpılmasın diye)."""
        rated = TitleState.objects.filter(title=OuterRef("pk"), rating__isnull=False).values("title")
        return self.annotate(
            avg_rating=Subquery(rated.annotate(a=Avg("rating")).values("a")[:1]),
            rating_count=Subquery(rated.annotate(c=Count("pk")).values("c")[:1]),
        )

    def search(self, q):
        for word in tr_normalize(q).split():
            self = self.filter(search_text__contains=word)
        return self


class Title(models.Model):
    FILM = "film"
    SERIES = "dizi"
    KIND_CHOICES = [(FILM, "Film"), (SERIES, "Dizi")]

    kind = models.CharField("tür", max_length=10, choices=KIND_CHOICES, default=FILM)
    name = models.CharField("ad", max_length=200)
    original_name = models.CharField("orijinal ad", max_length=200, blank=True)
    aka = models.CharField("diğer adlar", max_length=400, blank=True, help_text="Aramada da bulunsun diye; | ile ayrılır")
    slug = models.SlugField(max_length=220, unique=True)
    year = models.PositiveIntegerField("yıl", null=True, blank=True)
    end_year = models.PositiveIntegerField("bitiş yılı", null=True, blank=True)
    tagline = models.CharField("slogan", max_length=255, blank=True)
    overview = models.TextField("özet", blank=True)
    genres = models.ManyToManyField(Genre, related_name="titles", blank=True, verbose_name="türler")
    director = models.CharField("yönetmen / yaratıcı", max_length=200, blank=True)
    cast = models.CharField("oyuncular", max_length=500, blank=True, help_text="Virgülle ayırın")
    runtime = models.PositiveIntegerField("süre (dk)", null=True, blank=True)
    seasons = models.PositiveIntegerField("sezon", null=True, blank=True)
    country = models.CharField("ülke", max_length=100, blank=True)
    poster_url = models.URLField("afiş", blank=True)
    backdrop_url = models.URLField("arka plan", blank=True)
    tmdb_id = models.PositiveIntegerField(null=True, blank=True)
    popularity = models.FloatField("popülerlik", default=0, db_index=True)
    tmdb_synced_at = models.DateTimeField("TMDB'den son tam güncelleme", null=True, blank=True)
    search_text = models.TextField(blank=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    objects = TitleQuerySet.as_manager()

    class Meta:
        ordering = ["-year", "name"]
        verbose_name = "yapım"
        verbose_name_plural = "yapımlar"
        constraints = [
            models.UniqueConstraint(fields=["kind", "tmdb_id"], name="uniq_tmdb_per_kind"),
        ]

    def __str__(self):
        return f"{self.name} ({self.year_label})"

    def save(self, *args, **kwargs):
        if not self.slug:
            base = tr_slugify(f"{self.name}-{self.year or ''}") or "yapim"
            slug, i = base, 2
            while Title.objects.filter(slug=slug).exclude(pk=self.pk).exists():
                slug, i = f"{base}-{i}", i + 1
            self.slug = slug
        self.search_text = tr_normalize(" ".join([self.name, self.original_name, self.aka, self.director, self.cast]))
        super().save(*args, **kwargs)

    def get_absolute_url(self):
        return reverse("title_detail", args=[self.slug])

    @property
    def is_series(self):
        return self.kind == self.SERIES

    @property
    def year_label(self):
        if not self.year:
            return "—"
        if self.is_series and self.end_year != self.year:
            return f"{self.year}–{self.end_year or ''}"
        return str(self.year)

    def add_aka(self, name):
        names = [n for n in self.aka.split("|") if n]
        if name and name not in names:
            self.aka = "|".join(names + [name])[:400]

    @property
    def poster_small(self):
        return self.poster_url.replace("/w500/", "/w185/") if self.poster_url else ""

    @property
    def cast_list(self):
        return [c.strip() for c in self.cast.split(",") if c.strip()]

    @property
    def hue(self):
        """Afişi olmayan yapımlar için sabit bir renk tonu."""
        return int(hashlib.md5(self.slug.encode()).hexdigest()[:4], 16) % 360


class Profile(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="profile")
    display_name = models.CharField("görünen ad", max_length=60, blank=True)
    bio = models.TextField("hakkımda", max_length=500, blank=True)
    location = models.CharField("konum", max_length=80, blank=True)

    def __str__(self):
        return self.name

    @property
    def name(self):
        return self.display_name or self.user.username

    @property
    def hue(self):
        return int(hashlib.md5(self.user.username.encode()).hexdigest()[:4], 16) % 360


class Follow(models.Model):
    follower = models.ForeignKey(User, on_delete=models.CASCADE, related_name="following_set")
    following = models.ForeignKey(User, on_delete=models.CASCADE, related_name="follower_set")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["follower", "following"], name="uniq_follow"),
            models.CheckConstraint(condition=~models.Q(follower=models.F("following")), name="no_self_follow"),
        ]


class TitleState(models.Model):
    """Kullanıcının bir yapımla ilgili güncel durumu: izledi mi, kaç puan verdi."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="title_states")
    title = models.ForeignKey(Title, on_delete=models.CASCADE, related_name="states")
    watched = models.BooleanField(default=False)
    rating = models.PositiveSmallIntegerField(null=True, blank=True, validators=rating_validators)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "title"], name="uniq_state")]

    @property
    def stars(self):
        return self.rating / 2 if self.rating else None


class WatchlistItem(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="watchlist")
    title = models.ForeignKey(Title, on_delete=models.CASCADE, related_name="watchlisted")
    added_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-added_at"]
        constraints = [models.UniqueConstraint(fields=["user", "title"], name="uniq_watchlist")]


class Favorite(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="favorites")
    title = models.ForeignKey(Title, on_delete=models.CASCADE, related_name="favorited")
    added_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["added_at"]
        constraints = [models.UniqueConstraint(fields=["user", "title"], name="uniq_favorite")]


class Review(models.Model):
    """İzleme günlüğü kaydı. Metin isteğe bağlıdır; metin varsa inceleme olarak görünür."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="reviews")
    title = models.ForeignKey(Title, on_delete=models.CASCADE, related_name="reviews")
    watched_on = models.DateField("izleme tarihi", null=True, blank=True)
    rating = models.PositiveSmallIntegerField(null=True, blank=True, validators=rating_validators)
    text = models.TextField("düşüncelerin", blank=True)
    spoiler = models.BooleanField("spoiler içeriyor", default=False)
    rewatch = models.BooleanField("tekrar izleme", default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def get_absolute_url(self):
        return reverse("review_detail", args=[self.pk])

    @property
    def stars(self):
        return self.rating / 2 if self.rating else None


class ReviewLike(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="review_likes")
    review = models.ForeignKey(Review, on_delete=models.CASCADE, related_name="likes")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "review"], name="uniq_review_like")]


class Comment(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="comments")
    review = models.ForeignKey(Review, on_delete=models.CASCADE, related_name="comments")
    text = models.TextField("yorum", max_length=1000)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]


class UserList(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="lists")
    name = models.CharField("liste adı", max_length=120)
    description = models.TextField("açıklama", blank=True)
    ranked = models.BooleanField("sıralı liste", default=False, help_text="Numaralı sıralama göster")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]
        verbose_name = "liste"
        verbose_name_plural = "listeler"

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse("list_detail", args=[self.pk])


class ListItem(models.Model):
    list = models.ForeignKey(UserList, on_delete=models.CASCADE, related_name="items")
    title = models.ForeignKey(Title, on_delete=models.CASCADE, related_name="list_items")
    position = models.PositiveIntegerField(default=0)
    note = models.CharField("not", max_length=300, blank=True)

    class Meta:
        ordering = ["position", "id"]
        constraints = [models.UniqueConstraint(fields=["list", "title"], name="uniq_list_item")]


class ListLike(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="list_likes")
    list = models.ForeignKey(UserList, on_delete=models.CASCADE, related_name="likes")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "list"], name="uniq_list_like")]
