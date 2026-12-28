import hashlib
import uuid

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models.signals import post_delete
from django.dispatch import receiver
from django.db.models import Avg, Count, Exists, OuterRef, Q, Subquery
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
    is_anime = models.BooleanField("anime", default=False, db_index=True,
                                   help_text="Japon animasyonu (TMDB: Animasyon türü + Japonca ya da Japonya yapımı)")
    poster_url = models.URLField("afiş", blank=True)
    backdrop_url = models.URLField("arka plan", blank=True)
    tmdb_id = models.PositiveIntegerField(null=True, blank=True)
    popularity = models.FloatField("popülerlik", default=0, db_index=True)
    vote_count = models.PositiveIntegerField("TMDB oy sayısı", default=0, db_index=True)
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
    def director_list(self):
        return [d.strip() for d in self.director.split(",") if d.strip()]

    @property
    def hue(self):
        """Afişi olmayan yapımlar için sabit bir renk tonu."""
        return int(hashlib.md5(self.slug.encode()).hexdigest()[:4], 16) % 360


class GoogleAccount(models.Model):
    """Kullanıcının bağladığı Google hesabı. sub, Google'ın değişmeyen hesap kimliğidir (e-posta değişebilir)."""
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="google")
    sub = models.CharField(max_length=255, unique=True)
    email = models.EmailField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.user} ↔ {self.email or self.sub}"


def avatar_path(instance, filename):
    # Rastgele ad: eski fotoğraf tarayıcı önbelleğinde kalmasın, adresi tahmin edilemesin
    return f"avatars/{uuid.uuid4().hex}.jpg"


class Profile(models.Model):
    # Gizlilik: her bölüm için kimin görebileceği. Sahibi kendi profilini her zaman tam görür.
    EVERYONE, FOLLOWING, ONLY_ME = "herkes", "takip", "ben"
    VISIBILITY = [(EVERYONE, "Herkes"), (FOLLOWING, "Takip ettiklerim"), (ONLY_ME, "Yalnız ben")]
    SECTIONS = {
        "watched": "İzlediklerim, günlüğüm ve puanlarım",
        "reviews": "İncelemelerim",
        "watchlist": "İzleme listem",
        "lists": "Listelerim",
        "favorites": "Favorilerim",
        "follows": "Takipçilerim ve takip ettiklerim",
    }

    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="profile")
    display_name = models.CharField("görünen ad", max_length=60, blank=True)
    bio = models.TextField("hakkımda", max_length=500, blank=True)
    avatar = models.ImageField("profil fotoğrafı", upload_to=avatar_path, blank=True)
    is_private = models.BooleanField("gizli profil", default=False)
    # Gizli profilde her şeyi kim görür (açıkken bölüm bölüm seçimler devre dışı kalır, kapanınca geri gelir)
    private_level = models.CharField("gizli profilde görebilenler", max_length=6, default=FOLLOWING,
                                     choices=[(FOLLOWING, "Takip ettiklerim"), (ONLY_ME, "Yalnız ben")])
    watched_visibility = models.CharField(SECTIONS["watched"], max_length=6, choices=VISIBILITY, default=EVERYONE)
    reviews_visibility = models.CharField(SECTIONS["reviews"], max_length=6, choices=VISIBILITY, default=EVERYONE)
    watchlist_visibility = models.CharField(SECTIONS["watchlist"], max_length=6, choices=VISIBILITY, default=EVERYONE)
    lists_visibility = models.CharField(SECTIONS["lists"], max_length=6, choices=VISIBILITY, default=EVERYONE)
    favorites_visibility = models.CharField(SECTIONS["favorites"], max_length=6, choices=VISIBILITY, default=EVERYONE)
    follows_visibility = models.CharField(SECTIONS["follows"], max_length=6, choices=VISIBILITY, default=EVERYONE)

    def __str__(self):
        return self.name

    def visibility(self, section):
        """Bölümün geçerli görünürlüğü: gizli profilde bölüm seçimleri yerine gizli profil seviyesi geçerlidir."""
        return self.private_level if self.is_private else getattr(self, f"{section}_visibility")

    def hidden_for(self, viewer):
        """Bu kişinin profilinde viewer'dan gizlenen bölümler."""
        if viewer.is_authenticated and viewer.pk == self.user_id:
            return set()
        levels = {s: self.visibility(s) for s in self.SECTIONS}
        if any(v == self.FOLLOWING for v in levels.values()):
            follows_viewer = viewer.is_authenticated and Follow.objects.filter(follower_id=self.user_id, following=viewer).exists()
        else:
            follows_viewer = False
        return {s for s, v in levels.items() if v == self.ONLY_ME or (v == self.FOLLOWING and not follows_viewer)}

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


class ReviewQuerySet(models.QuerySet):
    def with_rewatch_no(self):
        """Tekrar izleme kayıtlarına sıra numarası: o yapımın kaçıncı tekrar izlemesi (1, 2, 3…)."""
        before = (Review.objects.filter(user=OuterRef("user"), title=OuterRef("title"), rewatch=True, pk__lte=OuterRef("pk"))
                  .values("user").annotate(c=Count("pk")).values("c"))
        return self.annotate(rewatch_upto=Subquery(before, output_field=models.IntegerField()))

    def viewings(self):
        """Gerçek izlemeler. Bir filme yazılan ek yorumlar yeni izleme sayılmaz: filmde ilk kayıt ve
        "tekrar izledim" kayıtları sayılır. Dizilerde her kayıt o gün izlenen bölümleri anlatır, hepsi sayılır."""
        first_films = (Review.objects.filter(rewatch=False, title__kind=Title.FILM)
                       .values("user", "title").annotate(first=models.Min("pk")).values("first"))
        return self.filter(models.Q(rewatch=True) | models.Q(title__kind=Title.SERIES) | models.Q(pk__in=first_films))

    def recently_watched(self):
        """Son izledikleri: her yapım bir kez (filmde ilk izleme, dizide en son kayıt), tekrar izlemeler ayrıca."""
        first_films = (Review.objects.filter(rewatch=False, title__kind=Title.FILM)
                       .values("user", "title").annotate(x=models.Min("pk")).values("x"))
        last_series = (Review.objects.filter(rewatch=False, title__kind=Title.SERIES)
                       .values("user", "title").annotate(x=models.Max("pk")).values("x"))
        return self.filter(models.Q(rewatch=True) | models.Q(pk__in=first_films) | models.Q(pk__in=last_series))


class Review(models.Model):
    """İzleme günlüğü kaydı. Metin isteğe bağlıdır; metin varsa inceleme olarak görünür."""

    objects = ReviewQuerySet.as_manager()

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="reviews")
    title = models.ForeignKey(Title, on_delete=models.CASCADE, related_name="reviews")
    watched_on = models.DateField("izleme tarihi", null=True, blank=True)
    rating = models.PositiveSmallIntegerField(null=True, blank=True, validators=rating_validators)
    text = models.TextField("düşüncelerin", max_length=5000, blank=True)
    spoiler = models.BooleanField("spoiler içeriyor", default=False)
    rewatch = models.BooleanField("tekrar izleme", default=False)
    episodes = models.PositiveSmallIntegerField(
        "bölüm sayısı", default=1, validators=[MinValueValidator(1), MaxValueValidator(99)],
        help_text="Eski kayıtlar için; formda artık sorulmuyor, yeni kayıtlarda hep 1",
    )
    quick = models.BooleanField("hızlı kayıt", default=False, editable=False, help_text="İzledim düğmesiyle açıldı")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def get_absolute_url(self):
        return reverse("review_detail", args=[self.pk])

    @property
    def stars(self):
        return self.rating / 2 if self.rating else None

    @property
    def rewatch_no(self):
        """Kaçıncı tekrar izleme; tekrar izleme değilse None."""
        if not self.rewatch:
            return None
        n = getattr(self, "rewatch_upto", None)
        if n is None:
            n = Review.objects.filter(user_id=self.user_id, title_id=self.title_id, rewatch=True, pk__lte=self.pk).count()
        return n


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


class Person(models.Model):
    """TMDB'deki bir kişi. Aynı adı taşıyan farklı kişiler TMDB kimliğiyle ayrılır."""

    tmdb_id = models.PositiveIntegerField(unique=True)
    name = models.CharField("ad", max_length=200, db_index=True)

    class Meta:
        verbose_name = "kişi"
        verbose_name_plural = "kişiler"

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse("person_detail", args=[self.tmdb_id])


class Credit(models.Model):
    DIRECTOR = "director"
    CREATOR = "creator"
    CAST = "cast"
    ROLE_CHOICES = [(DIRECTOR, "Yönetmen"), (CREATOR, "Yaratıcı"), (CAST, "Oyuncu")]

    title = models.ForeignKey(Title, on_delete=models.CASCADE, related_name="credits")
    person = models.ForeignKey(Person, on_delete=models.CASCADE, related_name="credits")
    role = models.CharField(max_length=10, choices=ROLE_CHOICES)
    order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["order"]
        constraints = [models.UniqueConstraint(fields=["title", "person", "role"], name="uniq_credit")]
        indexes = [models.Index(fields=["person", "role"])]


@receiver(post_delete, sender=Profile)
def delete_avatar_file(sender, instance, **kwargs):
    """Hesap silinince profil fotoğrafı dosyası da diskten silinsin."""
    if instance.avatar:
        instance.avatar.storage.delete(instance.avatar.name)


def hidden_users(viewer, section):
    """`section` bölümünü viewer'dan gizleyen kullanıcıların kimlikleri (alt sorgu olarak kullanılır)."""
    field = f"profile__{section}_visibility"
    only_me = (Q(profile__is_private=False, **{field: Profile.ONLY_ME})
               | Q(profile__is_private=True, profile__private_level=Profile.ONLY_ME))
    followers_only = (Q(profile__is_private=False, **{field: Profile.FOLLOWING})
                      | Q(profile__is_private=True, profile__private_level=Profile.FOLLOWING))
    from django.contrib.auth import get_user_model
    users = get_user_model().objects.all()
    if viewer.is_authenticated:
        users = users.exclude(pk=viewer.pk).annotate(
            follows_viewer=Exists(Follow.objects.filter(follower=OuterRef("pk"), following=viewer)))
        followers_only &= Q(follows_viewer=False)
    return users.filter(only_me | followers_only).values("pk")
