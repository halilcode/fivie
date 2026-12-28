import json
from functools import wraps
from urllib.parse import urlencode, urlsplit
from datetime import date, timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model, login, logout
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Exists, F, Max, Min, OuterRef, Prefetch, Q, Subquery
from django.db.models import prefetch_related_objects
from django.middleware.csrf import get_token
from django.http import Http404, HttpResponse, JsonResponse
from django.contrib.auth import views as auth_views
from django.shortcuts import get_object_or_404, redirect, render, resolve_url
from django.urls import Resolver404, resolve, reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import activity, throttle, tmdb
from . import twin as twin_lib
from .backends import user_for_email
from .forms import AccountForm, CommentForm, DeleteAccountForm, ListForm, LoginForm, ProfileForm, ReviewForm
from .models import (
    Comment, Credit, Favorite, Follow, Genre, ListItem, ListLike, Review, ReviewLike, Title,
    Person, Profile, TitleState, UserList, WatchlistItem, hidden_users, tr_normalize,
)

User = get_user_model()


# ---------------------------------------------------------------- yardımcılar

def is_htmx(request):
    return request.headers.get("HX-Request") == "true"


def came_from(request):
    """İsteğin geldiği sayfa (yalnız bu sitedense), yoksa ana sayfa."""
    referer = request.META.get("HTTP_REFERER", "")
    if referer and url_has_allowed_host_and_scheme(referer, allowed_hosts={request.get_host()},
                                                   require_https=request.is_secure()):
        parts = urlsplit(referer)
        return parts.path + (f"?{parts.query}" if parts.query else "")
    return "/"


def post_login_required(view):
    """Yalnız POST kabul eden işlemler (kaydet, beğen, takip et…) için giriş şartı.
    Giriş yapılmamışsa giriş sayfasına gönderir; girişten sonra işlemin kendi adresine değil
    (orası tarayıcıyla açılınca 405 verir) isteğin yapıldığı sayfaya döner."""
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if request.user.is_authenticated:
            return view(request, *args, **kwargs)
        url = f"{resolve_url(settings.LOGIN_URL)}?{urlencode({'next': came_from(request)})}"
        if is_htmx(request):  # htmx giriş sayfasını düğmenin içine koymasın: sayfanın tamamı gitsin
            response = HttpResponse(status=204)
            response["HX-Redirect"] = url
            return response
        return redirect(url)
    wrapper.post_only = True
    return wrapper


def safe_after_login(path):
    """Giriş sonrası dönülecek adres yalnız POST kabul eden bir işlemse (eski bir bağlantıdan gelmiş olabilir)
    onun ait olduğu sayfaya döner: /y/film/kaydet/ → /y/film/, /inceleme/5/begen/ → /inceleme/5/."""
    while path and path != "/":
        try:
            match = resolve(path)
        except Resolver404:
            return path
        if not getattr(match.func, "post_only", False):
            return path
        path = path.rstrip("/").rsplit("/", 1)[0] + "/"
    return "/"


REPLY_PREVIEW = 2  # inceleme kartlarında gösterilen ilk yanıt sayısı


def visible_reviews(qs, viewer):
    """Gizlilik: yazılı incelemeler sahibinin "İncelemelerim", yazısız izleme kayıtları "İzlediklerim" ayarına uyar."""
    return (qs.exclude(Q(user__in=hidden_users(viewer, "reviews")) & ~Q(text=""))
              .exclude(Q(user__in=hidden_users(viewer, "watched")) & Q(text="")))


def reviews_for(user):
    qs = visible_reviews(Review.objects, user)
    qs = qs.select_related("user__profile", "title").with_rewatch_no().annotate(
        like_count=Count("likes", distinct=True),
        comment_count=Count("comments", distinct=True),
    ).order_by("-created_at").prefetch_related(
        # Kartın altında ilk iki yanıt; devamı inceleme sayfasında
        Prefetch("comments", to_attr="preview_comments",
                 queryset=Comment.objects.select_related("user__profile").order_by("created_at", "pk")[:REPLY_PREVIEW]))
    if user.is_authenticated:
        qs = qs.annotate(liked=Exists(ReviewLike.objects.filter(review=OuterRef("pk"), user=user)))
    return qs


def favorites_with_rating(person):
    """Profildeki favoriler; her afişin altına kişinin o yapıma verdiği güncel puan (.fav_rating) yazılır."""
    rating = TitleState.objects.filter(user=person, title=OuterRef("title")).values("rating")[:1]
    favs = person.favorites.select_related("title").annotate(fav_rating=Subquery(rating))
    titles = []
    for f in favs:
        f.title.fav_rating = f.fav_rating
        titles.append(f.title)
    return titles


def lists_for(user):
    qs = UserList.objects.exclude(user__in=hidden_users(user, "lists")).select_related("user__profile").annotate(
        item_count=Count("items", distinct=True),
        like_count=Count("likes", distinct=True),
    ).order_by("-updated_at").prefetch_related(Prefetch("items", queryset=ListItem.objects.select_related("title")))
    if user.is_authenticated:
        qs = qs.annotate(liked=Exists(ListLike.objects.filter(list=OuterRef("pk"), user=user)))
    return qs


def title_context(request, title):
    """Bir yapımın kullanıcıya özel aksiyon kutusu için gereken veriler."""
    ctx = {"title": title, "state": None, "in_watchlist": False, "is_favorite": False, "my_lists": []}
    if request.user.is_authenticated:
        u = request.user
        ctx["state"] = TitleState.objects.filter(user=u, title=title).first()
        ctx["in_watchlist"] = WatchlistItem.objects.filter(user=u, title=title).exists()
        ctx["is_favorite"] = Favorite.objects.filter(user=u, title=title).exists()
        ctx["my_lists"] = u.lists.annotate(
            has_title=Exists(ListItem.objects.filter(list=OuterRef("pk"), title=title))
        )
        if not ctx["in_watchlist"] or (ctx["state"] and ctx["state"].watched):
            ctx["loss"] = watch_record(u, title, ctx["state"])
    return ctx


def watch_record(user, title, state=None):
    """İzledim kalkınca ya da İzleyeceğim'e geçince silinecek olanlar: puan, yorumlar ve elle eklenen
    günlük kayıtları. İzledim'in kendiliğinden açtığı kayıtlar sayılmaz; onlar zaten sessizce gider.
    plural: uyarıda "bu" mu "bunlar" mı silinecek."""
    entries = Review.objects.filter(user=user, title=title, quick=False)
    reviews = entries.exclude(text="").count()
    rated = bool(state and state.rating) or entries.filter(rating__isnull=False).exists() \
        or Review.objects.filter(user=user, title=title, quick=True, rating__isnull=False).exists()
    other = entries.filter(text="").count()
    parts = (["puanın"] if rated else []) + ([f"{reviews} yorumun"] if reviews else []) + \
            ([f"{other} günlük kaydın"] if other else [])
    if not parts:
        return None
    text = parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " ve " + parts[-1]
    plural = len(parts) > 1 or reviews > 1 or other > 1
    return {"text": text, "plural": plural, "rated": rated, "reviews": reviews, "entries": other}


def forget_watch(user, title, state):
    """Onaylanınca: puan, yorumlar (beğeni ve yanıtlarıyla) ve tüm günlük kayıtları silinir, İzledim kalkar."""
    Review.objects.filter(user=user, title=title).delete()
    if state:
        unwatch(user, title, state)


def ask_first(request, title, action):
    """Silinecek bir şey varsa ve onay gelmediyse hiçbir şeyi değiştirmeden onay penceresini açık döndürür."""
    ctx = title_context(request, title)
    ctx["ask"] = action
    return render(request, "partials/title_actions.html", ctx)


def render_actions(request, title):
    return render(request, "partials/title_actions.html", title_context(request, title))


def get_state(user, title):
    return TitleState.objects.get_or_create(user=user, title=title)[0]


def unwatch(user, title, state):
    """İzledim işaretini kaldırır: puan da gider, İzledim düğmesinin açtığı günlük kayıtları silinir.
    Elle eklenen günlük kayıtlarına dokunulmaz."""
    state.watched, state.rating = False, None
    state.save()
    Review.objects.filter(user=user, title=title, quick=True).delete()


def viewing_of(user, title, pk=None):
    """Bir izlemenin kayıtları. "Tekrar izledim" kaydı yeni bir izleme başlatır; ondan sonra eklenen
    yorumlar o izlemeye aittir. pk verilmezse şu anki (en son) izleme."""
    rewatches = Review.objects.filter(user=user, title=title, rewatch=True)
    if pk is None:
        start, end = rewatches.aggregate(m=Max("pk"))["m"], None
    else:
        start = rewatches.filter(pk__lte=pk).aggregate(m=Max("pk"))["m"]
        end = rewatches.filter(pk__gt=pk).aggregate(m=Min("pk"))["m"]
    qs = Review.objects.filter(user=user, title=title)
    if start:
        qs = qs.filter(pk__gte=start)
    if end:
        qs = qs.filter(pk__lt=end)
    return qs


def sync_rating(user, title, rating, pk=None):
    """Her izlemenin tek puanı vardır: o izlemenin bütün yorumları aynı puanı taşır.
    İlk izlemenin puanı tekrar izlemeleri, tekrar izlemeninki önceki izlemeleri etkilemez."""
    viewing_of(user, title, pk).update(rating=rating)


def viewing_review_counts(user, title_ids):
    """Her kaydın ait olduğu izlemede kaç yorum (metinli kayıt) var: {kayıt pk: sayı}."""
    group, counts, key_of = {}, {}, {}
    entries = Review.objects.filter(user=user, title_id__in=title_ids).order_by("pk").values_list("pk", "title_id", "rewatch", "text")
    for pk, title_id, rewatch, text in entries:
        if rewatch:
            group[title_id] = group.get(title_id, 0) + 1
        key = key_of[pk] = (title_id, group.get(title_id, 0))
        if text:
            counts[key] = counts.get(key, 0) + 1
    return {pk: counts.get(key, 0) for pk, key in key_of.items()}


def is_current_viewing(user, title, pk):
    return not Review.objects.filter(user=user, title=title, rewatch=True, pk__gt=pk).exists()


def log_quick_watch(user, title, rating=None):
    """İzledim'e basılınca bugünün tarihiyle günlük kaydı açar; o gün için zaten kayıt varsa açmaz."""
    today = timezone.localdate()
    if not Review.objects.filter(user=user, title=title, watched_on=today).exists():
        Review.objects.create(user=user, title=title, watched_on=today, rating=rating, quick=True)


# ---------------------------------------------------------------- vitrin

def home_wall(kind, size=15):
    """Bu hafta en çok izlenenler: önce fivie'de son 7 günde günlüğe en çok eklenenler, kalanı TMDB popülerliğiyle dolar."""
    base = Title.objects.with_stats().filter(kind=kind)
    since = timezone.localdate() - timedelta(days=7)
    buzz = list(
        base.filter(reviews__created_at__date__gte=since)
        .annotate(buzz=Count("reviews", distinct=True))
        .order_by("-buzz", "-popularity")[:size]
    )
    rest = base.filter(popularity__gt=0).exclude(poster_url="").exclude(pk__in=[t.pk for t in buzz])
    return buzz + list(rest.order_by("-popularity")[: size - len(buzz)])


WEEKDAYS = ["Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar"]


def day_label(day):
    today = timezone.localdate()
    if day == today:
        return "Bugün"
    if day == today - timedelta(days=1):
        return "Dün"
    return WEEKDAYS[day.weekday()]


def friends_this_week(user, limit=6, per_person=4):
    """Takip edilenlerin son 7 günde günlüğe ekledikleri, kişi kişi.
    Her kişi için: kaç film / dizi / inceleme ve yapım yapım ne izlediği, kaç puan verdiği, ne yazdığı."""
    since = timezone.localdate() - timedelta(days=6)
    entries = list(
        visible_reviews(Review.objects.filter(user__in=user.following_set.values("following")), user)
        .filter(Q(watched_on__gte=since) | Q(watched_on__isnull=True, created_at__date__gte=since))
        .select_related("user__profile", "title")
        .with_rewatch_no()
        .order_by("-created_at")
    )
    viewing_ids = set(Review.objects.filter(pk__in=[r.pk for r in entries]).viewings().values_list("pk", flat=True))
    people = {}
    for r in entries:  # en yeniden eskiye
        p = people.setdefault(r.user_id, {"user": r.user, "films": 0, "series": 0, "reviews": 0, "items": {}})
        if r.pk in viewing_ids:  # aynı filme ek yorum yeni izleme sayılmaz
            if r.title.is_series:
                p["series"] += 1
            else:
                p["films"] += 1
        p["reviews"] += bool(r.text)
        # Yapım başına tek satır: en son kayıt (puan, tarih, tekrar rozeti) ve en son yazdığı inceleme
        item = p["items"].setdefault(r.title_id, {"entry": r, "title": r.title, "review": None})
        if r.text and item["review"] is None:
            item["review"] = r
    out = []
    for p in list(people.values())[:limit]:
        items = list(p["items"].values())
        for it in items:
            e = it["entry"]
            it["day"] = day_label(e.watched_on or timezone.localdate(e.created_at))
            it["url"] = (it["review"] or e).get_absolute_url()
        parts = [f"{p['films']} film" if p["films"] else "", f"{p['series']} dizi" if p["series"] else "",
                 f"{p['reviews']} inceleme" if p["reviews"] else ""]
        p["text"] = " · ".join(x for x in parts if x)
        p["more"] = max(0, len(items) - per_person)
        p["items"] = items[:per_person]
        out.append(p)
    return out


def hero_diary(viewer, size=4):
    """Karşılama alanındaki canlı günlük: herkese açık son puanlı kayıtlar (yapım başına bir, kişi başına en çok iki)."""
    rows, titles, per_user = [], set(), {}
    qs = (visible_reviews(Review.objects.filter(rating__isnull=False), viewer)
          .exclude(title__poster_url="").select_related("user__profile", "title").order_by("-created_at")[:60])
    for r in qs:
        if r.title_id in titles or per_user.get(r.user_id, 0) >= 2:
            continue
        titles.add(r.title_id)
        per_user[r.user_id] = per_user.get(r.user_id, 0) + 1
        r.day = r.watched_on or timezone.localdate(r.created_at)
        rows.append(r)
        if len(rows) == size:
            break
    return rows


def home(request):
    ctx = {
        "film_wall": home_wall(Title.FILM),
        "series_wall": home_wall(Title.SERIES),
        # TMDB'de en çok oy alanlar: en çok izlenenlerin en iyi göstergesi
        "all_time_films": Title.objects.with_stats().filter(kind=Title.FILM, vote_count__gt=0).order_by("-vote_count")[:20],
        "all_time_series": Title.objects.with_stats().filter(kind=Title.SERIES, vote_count__gt=0).order_by("-vote_count")[:20],
        "featured_lists": lists_for(request.user).order_by("-like_count", "-updated_at")[:8],
    }
    if request.user.is_authenticated:
        u = request.user
        ctx["activity"] = activity.watch_activity(u)
        ctx["unrated"] = (
            TitleState.objects.filter(user=u, watched=True, rating__isnull=True)
            .select_related("title").order_by("-updated_at")[:6]
        )
        ctx["friends"] = friends_this_week(u)
    else:
        ctx["hero_posters"] = Title.objects.exclude(poster_url="").order_by("-popularity")[:12]
        ctx["hero_diary"] = hero_diary(request.user)
        ctx["counts"] = {
            "titles": Title.objects.count(),
            "reviews": Review.objects.exclude(text="").count(),
            "users": User.objects.count(),
        }
    return render(request, "core/home.html", ctx)


SORTS = {
    "populer": ("Popüler", None),
    "topluluk": ("fivie'de çok izlenen", None),
    "puan": ("En yüksek puan", None),
    # Yılı bilinmeyenler her iki sırada da sona (PostgreSQL boşları azalan sırada başa koyar)
    "yeni": ("En yeni", F("year").desc(nulls_last=True)),
    "eski": ("En eski", F("year").asc(nulls_last=True)),
    "az": ("A → Z", "name"),
}


ANIME_KINDS = {"dizi": Title.SERIES, "film": Title.FILM}


def browse(request, kind=None):
    if kind not in (None, Title.FILM, Title.SERIES, "anime"):
        raise Http404
    qs = Title.objects.with_stats()
    anime_kind = None
    if kind == "anime":  # Animeler: dizi ve film birlikte; ?tip= ile ayrılır
        qs = qs.filter(is_anime=True)
        anime_kind = request.GET.get("tip") if request.GET.get("tip") in ANIME_KINDS else None
        if anime_kind:
            qs = qs.filter(kind=ANIME_KINDS[anime_kind])
    elif kind:
        qs = qs.filter(kind=kind)
    genre = request.GET.get("tur")
    if genre:
        qs = qs.filter(genres__slug=genre)
    sort = request.GET.get("sirala", "populer")
    if sort not in SORTS:
        sort = "populer"
    if sort == "populer":
        qs = qs.order_by("-popularity", "name")
    elif sort == "topluluk":
        qs = qs.filter(states__isnull=False).annotate(pop=Count("states", distinct=True)).order_by("-pop", "-popularity")
    elif sort == "puan":
        qs = qs.filter(pk__in=TitleState.objects.filter(rating__isnull=False).values("title"))
        qs = qs.order_by(F("avg_rating").desc(nulls_last=True), "-popularity")
    else:
        qs = qs.order_by(SORTS[sort][1], "name")

    page = Paginator(qs, 30).get_page(request.GET.get("sayfa"))
    # Tür/sıralama değişince yalnız liste kutusu gelir (sayfa yenilenmez)
    template = "partials/browse_body.html" if request.headers.get("HX-Target") == "browse" else "core/browse.html"
    return render(request, template, {
        "kind": kind,
        "page": page,
        # Animelerin hepsi Animasyon: o düğme anlamsız
        "genres": Genre.objects.exclude(name="Animasyon") if kind == "anime" else Genre.objects.all(),
        "genre": genre,
        "anime_kind": anime_kind,
        "sort": sort,
        "sorts": {k: v[0] for k, v in SORTS.items()},
        "anime_kinds": [(None, "Tümü"), ("dizi", "Anime dizileri"), ("film", "Anime filmleri")],
    })


def person(request):
    """Ada göre kişi: tek kişi varsa sayfasına gider, aynı adı taşıyan birden çok kişi varsa seçtirir."""
    name = " ".join(request.GET.get("ad", "").split())[:200]
    if not name:
        raise Http404
    people = list(Person.objects.filter(name=name))
    if not people:  # kişi kaydı henüz yoksa (TMDB'de olmayan yapımlar) aramaya düş
        return redirect(f"{reverse('search')}?{urlencode({'q': name})}")
    if len(people) == 1:
        return redirect(people[0])
    for p in people:
        credits = p.credits.select_related("title").order_by("-title__popularity")
        p.known_for = [c.title for c in credits[:4]]
        p.roles = person_roles({c.role for c in credits})
    people.sort(key=lambda p: -max((t.popularity for t in p.known_for), default=0))
    return render(request, "core/person_pick.html", {"name": name, "people": people})


def person_roles(roles):
    out = []
    if Credit.DIRECTOR in roles:
        out.append("Yönetmen")
    if Credit.CREATOR in roles:
        out.append("Dizi yaratıcısı")
    if Credit.CAST in roles:
        out.append("Oyuncu")
    return " · ".join(out)


def person_detail(request, tmdb_id):
    """Bir kişinin (TMDB kimliğiyle) fivie'deki tüm yapımları: yönettikleri/yarattıkları ve oynadıkları."""
    person = get_object_or_404(Person, tmdb_id=tmdb_id)
    credits = (
        Credit.objects.filter(person=person)
        .select_related("title").order_by(F("title__year").desc(nulls_last=True), "-title__popularity")
    )
    stats = {t.pk: t for t in Title.objects.with_stats().filter(credits__person=person).distinct()}
    directed, acted, seen = [], [], set()
    for c in credits:
        t = stats[c.title_id]
        bucket = acted if c.role == Credit.CAST else directed
        if (id(bucket), t.pk) not in seen:
            seen.add((id(bucket), t.pk))
            bucket.append(t)
    films, series = any(not t.is_series for t in directed), any(t.is_series for t in directed)
    parts = []
    if directed:
        role = "yönetmeni ya da yaratıcısı" if films and series else "yönetmeni" if films else "yaratıcısı"
        parts.append(f"{len(directed)} yapımın {role}")
    if acted:
        parts.append(f"{len(acted)} yapımda oyuncu")
    return render(request, "core/person.html", {
        "name": person.name, "person": person, "directed": directed, "acted": acted,
        "roles": person_roles({c.role for c in credits}),
        "directed_label": ("Yönettiği filmler ve yarattığı diziler" if films and series
                           else "Yönettiği filmler" if films else "Yarattığı diziler"),
        "summary": "fivie'de " + ", ".join(parts) + "." if parts else "fivie'de henüz yapımı yok.",
        "namesakes": Person.objects.filter(name=person.name).exclude(pk=person.pk).exists(),
        # paylaşım önizlemesi: arka planı olan en popüler yapımı
        "share_title": max((t for t in [*directed, *acted] if t.backdrop_url or t.poster_url),
                           key=lambda t: t.popularity, default=None),
    })


SEARCH_MAX = 100
# TMDB'ye giden arama ve içe aktarma sınırları (IP başına)
TMDB_SEARCH_LIMIT, TMDB_SEARCH_WINDOW = 120, 60
TMDB_IMPORT_LIMIT, TMDB_IMPORT_WINDOW = 30, 60 * 60


def tmdb_search_allowed(request):
    return not throttle.over(f"tmdb-ara:{throttle.client_ip(request)}", TMDB_SEARCH_LIMIT, TMDB_SEARCH_WINDOW)


def tmdb_import_allowed(request):
    return not throttle.over(f"tmdb-aktar:{throttle.client_ip(request)}", TMDB_IMPORT_LIMIT, TMDB_IMPORT_WINDOW)


def search(request):
    q = request.GET.get("q", "").strip()[:SEARCH_MAX]
    titles, users, lists = [], [], []
    if q:
        nq = tr_normalize(q)
        found = list(Title.objects.with_stats().search(q).order_by("-popularity")[:80])

        def relevance(t):
            names = [tr_normalize(n) for n in [t.name, t.original_name, *t.aka.split("|")] if n]
            return (nq not in names, not any(n.startswith(nq) for n in names), -t.popularity)
        titles = sorted(found, key=relevance)[:30]
        users = User.objects.select_related("profile").filter(
            Q(username__icontains=q) | Q(profile__display_name__icontains=q)
        )[:8]
        lists = lists_for(request.user).filter(name__icontains=q)[:6]
        if not titles and not users and not lists:
            # SQLite'ta Türkçe harflerde büyük/küçük harf duyarlılığına karşı sadeleştirilmiş tekrar dene
            nq = tr_normalize(q)
            users = [u for u in User.objects.select_related("profile")[:500] if nq in tr_normalize(u.profile.name)][:8]
    # TMDB'de arama (yerelde olmayanlar) sınırlı: sınır aşılınca yalnız fivie kataloğundan sonuç gelir
    remote_ok = bool(q) and tmdb_search_allowed(request)
    list_pk = request.GET.get("liste")
    if is_htmx(request) and list_pk and request.user.is_authenticated:
        lst = get_object_or_404(UserList, pk=list_pk, user=request.user)
        return render(request, "partials/list_add_results.html", {
            "q": q, "titles": titles[:8], "list_pk": lst.pk,
            "remote": tmdb.remote_results(q, titles[:8], limit=6) if remote_ok else [],
            "in_list": set(lst.items.values_list("title_id", flat=True)),
        })
    if is_htmx(request):
        remote = tmdb.remote_results(q, titles[:6], limit=max(2, 7 - len(titles[:6]))) if remote_ok else []
        return render(request, "partials/search_results.html",
                      {"q": q, "titles": titles[:6], "users": users[:3], "remote": remote, "quick": True})
    remote = tmdb.remote_results(q, titles, limit=18) if remote_ok else []
    return render(request, "core/search.html", {"q": q, "titles": titles, "users": users, "lists": lists, "remote": remote})


def tmdb_open(request, kind, tmdb_id):
    """TMDB'deki bir yapımı (yoksa) içe aktarıp sayfasına yönlendirir. Böylece tüm TMDB kataloğu erişilebilir."""
    if kind not in tmdb.PATH:
        raise Http404
    existing = Title.objects.filter(kind=kind, tmdb_id=tmdb_id).first()
    if existing:
        return redirect(existing)
    if not tmdb.enabled():
        raise Http404
    if not tmdb_import_allowed(request):
        messages.error(request, "Kısa sürede çok fazla yeni yapım açtın. Biraz sonra yeniden dene.")
        return redirect("home")
    try:
        return redirect(tmdb.import_title(kind, tmdb_id))
    except tmdb.TMDBNotFound:
        raise Http404
    except tmdb.TMDBError:
        messages.error(request, "TMDB'ye şu an ulaşılamıyor, birazdan tekrar dene.")
        return redirect("home")


# ---------------------------------------------------------------- yapım sayfası

def closest_title(slug):
    """Yanlış yazılmış yapım adresi (ör. yılı farklı: breaking-bad-2007) için aynı adlı, yılı en yakın yapım."""
    import re
    m = re.fullmatch(r"(.+)-(\d{4})(?:-\d+)?", slug)
    stem, year = (m.group(1), int(m.group(2))) if m else (slug, None)
    candidates = [t for t in Title.objects.filter(slug__startswith=stem + "-").only("slug", "year", "popularity")
                  if re.fullmatch(re.escape(stem) + r"-\d{4}(?:-\d+)?", t.slug)]
    if not candidates:
        return Title.objects.filter(slug=stem).first()
    return min(candidates, key=lambda t: (abs((t.year or 0) - year) if year else 0, -(t.popularity or 0)))


def title_detail(request, slug):
    base = Title.objects.filter(slug=slug).first()
    if base is None:
        near = closest_title(slug)
        if near is None:
            raise Http404
        return redirect(near.get_absolute_url())
    # Eskimişse ya da kişi kayıtları (yönetmen/oyuncu kimlikleri) henüz yoksa TMDB'den tazele
    if base.tmdb_id and (tmdb.is_stale(base) or not base.credits.exists()):
        tmdb.enrich(base, force=True)
    title = get_object_or_404(Title.objects.with_stats().prefetch_related("genres"), slug=slug)
    reviews = reviews_for(request.user).filter(title=title)
    histogram_raw = dict(
        TitleState.objects.filter(title=title, rating__isnull=False)
        .values_list("rating").annotate(c=Count("pk")).values_list("rating", "c")
    )
    top = max(histogram_raw.values(), default=0) or 1
    histogram = [{"v": v, "c": histogram_raw.get(v, 0), "pct": round(100 * histogram_raw.get(v, 0) / top)} for v in range(1, 11)]

    friends_reviews = None
    if request.user.is_authenticated:
        following = request.user.following_set.values("following")
        friends_reviews = reviews.filter(user__in=following)[:6]

    ctx = title_context(request, title)
    credits = list(title.credits.select_related("person"))
    ctx.update({
        "makers": [c.person for c in credits if c.role != Credit.CAST],
        "cast_people": [c.person for c in credits if c.role == Credit.CAST],
        "popular_reviews": reviews.exclude(text="").order_by("-like_count", "-created_at")[:8],
        "recent_reviews": reviews.exclude(text="").order_by("-created_at")[:8],
        "friends_reviews": friends_reviews,
        "histogram": histogram,
        "watch_count": TitleState.objects.filter(title=title, watched=True).count(),
        "watchlist_count": title.watchlisted.count(),
        "fav_count": title.favorited.count(),
        "in_lists": lists_for(request.user).filter(items__title=title).order_by("-like_count")[:4],
        "similar": Title.objects.with_stats().filter(genres__in=title.genres.all()).exclude(pk=title.pk)
                   .annotate(shared=Count("genres", distinct=True)).order_by("-shared", F("avg_rating").desc(nulls_last=True))[:7],
        "review_form": ReviewForm(initial={"watched_on": timezone.localdate(), "rating": (ctx["state"].rating if ctx["state"] else None)},
                                  user=request.user, title=title),
    })
    return render(request, "core/title_detail.html", ctx)


@post_login_required
@require_POST
def rate(request, slug):
    title = get_object_or_404(Title, slug=slug)
    try:
        value = int(request.POST.get("rating", 0))
    except ValueError:
        value = 0
    state = get_state(request.user, title)
    was_watched = state.watched
    if 1 <= value <= 10 and value != state.rating:
        state.rating, state.watched = value, True
    else:  # aynı yıldıza tekrar basmak puanı kaldırır
        state.rating = None
    state.save()
    if state.watched and not was_watched:  # puan vermek de izledim sayılır
        log_quick_watch(request.user, title, state.rating)
    sync_rating(request.user, title, state.rating)  # şu anki izlemenin bütün kayıtlarına işlenir
    if state.watched:
        WatchlistItem.objects.filter(user=request.user, title=title).delete()
    if request.POST.get("from") == "home":
        return render(request, "partials/unrated_card.html", {"s": state, "t": title, "done": True})
    return render_actions(request, title)


@post_login_required
@require_POST
def toggle_watched(request, slug):
    title = get_object_or_404(Title, slug=slug)
    state = get_state(request.user, title)
    if state.watched:
        if watch_record(request.user, title, state) and request.POST.get("confirm") != "1":
            return ask_first(request, title, "askUnwatch")
        with transaction.atomic():
            forget_watch(request.user, title, state)
    else:
        state.watched = True
        state.save()
        WatchlistItem.objects.filter(user=request.user, title=title).delete()  # izledim ile izleyeceğim birlikte olmaz
        log_quick_watch(request.user, title, state.rating)
    return render_actions(request, title)


@post_login_required
@require_POST
def toggle_watchlist(request, slug):
    title = get_object_or_404(Title, slug=slug)
    user = request.user
    item = WatchlistItem.objects.filter(user=user, title=title).first()
    if item:
        item.delete()
        return render_actions(request, title)
    # İzleyeceğim ile izledim birlikte olmaz. Puan, yorum ya da günlük kaydı varsa onaysız silinmez.
    state = TitleState.objects.filter(user=user, title=title).first()
    if watch_record(user, title, state) and request.POST.get("confirm") != "1":
        return ask_first(request, title, "askWatchlist")
    with transaction.atomic():
        forget_watch(user, title, state)
        WatchlistItem.objects.get_or_create(user=user, title=title)
    return render_actions(request, title)


@post_login_required
@require_POST
def toggle_favorite(request, slug):
    title = get_object_or_404(Title, slug=slug)
    fav, created = Favorite.objects.get_or_create(user=request.user, title=title)
    if not created:
        fav.delete()
    return render_actions(request, title)


# ---------------------------------------------------------------- incelemeler / günlük

DUPLICATE_WINDOW = timedelta(seconds=30)


def just_sent(qs):
    """Aynı içerik son 30 saniyede kaydedildiyse True: çift tıklamayla gelen ikinci gönderim."""
    return qs.filter(created_at__gte=timezone.now() - DUPLICATE_WINDOW).exists()

@post_login_required
@require_POST
def review_create(request, slug):
    title = get_object_or_404(Title, slug=slug)
    form = ReviewForm(request.POST, user=request.user, title=title)
    if form.is_valid():
        review = form.save(commit=False)
        review.user, review.title = request.user, title
        if just_sent(Review.objects.filter(user=request.user, title=title, quick=False, text=review.text,
                                           watched_on=review.watched_on, rewatch=review.rewatch)):
            return redirect(title)  # aynı kayıt az önce geldi: ikinci gönderim
        state = get_state(request.user, title)
        if not review.rating:  # yıldız seçilmediyse mevcut puanı günlüğe işle
            review.rating = state.rating
        # İzledim'in açtığı kayıt aynı izlemeyi anlatır; ayrıntılı kayıt onun yerini alır (tekrar izleme değilse)
        if not review.rewatch:
            Review.objects.filter(user=request.user, title=title, quick=True).delete()
        review.save()
        state.watched = True
        if review.rating:
            state.rating = review.rating
        state.save()
        # yeni puan bu izlemenin önceki yorumlarına da geçer; tekrar izlemeyse yalnız ona
        sync_rating(request.user, title, state.rating)
        WatchlistItem.objects.filter(user=request.user, title=title).delete()
        messages.success(request, "Günlüğüne eklendi! 🎬" if not review.text else "İncelemen yayında! ✨")
    else:
        messages.error(request, "Kayıt eklenemedi, alanları kontrol et.")
    return redirect(title)


def review_detail(request, pk):
    review = get_object_or_404(reviews_for(request.user), pk=pk)
    form = CommentForm()
    if request.method == "POST":
        if not request.user.is_authenticated:
            return redirect("login")
        form = CommentForm(request.POST)
        if form.is_valid():
            text = form.cleaned_data["text"]
            if not just_sent(Comment.objects.filter(user=request.user, review=review, text=text)):
                Comment.objects.create(user=request.user, review=review, text=text)
                messages.success(request, "Yanıtın eklendi.")
            return redirect(review)
    ctx = {
        "review": review,
        "comments": review.comments.select_related("user__profile"),
        "form": form,
        "likers": User.objects.filter(review_likes__review=review).select_related("profile")[:12],
    }
    if review.user == request.user:  # sil düğmeleri neyin gideceğini açıkça söylesin
        entries = viewing_entries(review)
        ctx.update({
            "is_viewing": is_viewing(review),
            "viewing_reviews": entries.exclude(text="").count(),
            "viewing_name": "bu bölüm kaydın" if review.title.is_series
                            else f"{review.rewatch_no}. tekrar izlemen" if review.rewatch else "ilk izlemen",
        })
    return render(request, "core/review_detail.html", ctx)


def render_thread(request, review, form=None, focus=False):
    """Kartın altında açılan yanıtların tamamı ve yanıt kutusu (partials/review_thread.html)."""
    return render(request, "partials/review_thread.html", {
        "r": review,
        "comments": list(review.comments.select_related("user__profile").order_by("created_at", "pk")),
        "form": form or CommentForm(),
        "focus": focus,
    })


def review_replies(request, pk):
    """İnceleme kartında yanıtları sayfa değiştirmeden açar; POST yeni yanıtı ekleyip listeyi yeniler."""
    review = get_object_or_404(visible_reviews(Review.objects, request.user), pk=pk)
    if not is_htmx(request):
        return redirect(review.get_absolute_url() + "#yorumlar")
    if request.method != "POST":
        return render_thread(request, review, focus=bool(request.GET.get("yaz")))
    if not request.user.is_authenticated:
        response = HttpResponse(status=204)
        response["HX-Redirect"] = f"{reverse('login')}?{urlencode({'next': review.get_absolute_url()})}"
        return response
    form = CommentForm(request.POST)
    if not form.is_valid():
        return render_thread(request, review, form=form, focus=True)
    text = form.cleaned_data["text"]
    if not just_sent(Comment.objects.filter(user=request.user, review=review, text=text)):
        Comment.objects.create(user=request.user, review=review, text=text)
    return render_thread(request, review)


@login_required
def review_edit(request, pk):
    review = get_object_or_404(Review, pk=pk, user=request.user)
    old_rating = review.rating  # form doğrulanınca kaydın alanları değişir
    form = ReviewForm(request.POST or None, instance=review)
    if request.method == "POST" and form.is_valid():
        review = form.save(commit=False)
        review.quick = False  # elle düzenlenen kayıt artık İzledim'i geri alınca silinmez
        if not review.rating:  # yıldız boş bırakıldıysa bu izlemenin puanı kalır
            review.rating = old_rating
        review.save()
        # puan yalnız bu kaydın ait olduğu izlemede değişir
        sync_rating(request.user, review.title, review.rating, pk=review.pk)
        if is_current_viewing(request.user, review.title, review.pk):
            state = get_state(request.user, review.title)
            state.rating, state.watched = review.rating, True
            state.save()
        messages.success(request, "Güncellendi.")
        return redirect(review)
    return render(request, "core/review_form.html", {"form": form, "review": review, "title": review.title})


@post_login_required
@require_POST
def review_delete(request, pk):
    """İzlemeyi sil: bu izleme günlükten çıkar, o izlemeye yazılan yorumlar da gider.
    İzleme sayılmayan ek bir yorumsa yalnız o kayıt silinir."""
    review = get_object_or_404(Review, pk=pk, user=request.user)
    title = review.title
    with transaction.atomic():
        viewing_entries(review).delete()
        fix_first_viewing(request.user, title)
        refresh_rating(request.user, title)
    messages.success(request, "İzleme günlüğünden silindi.")
    return redirect(title)


@post_login_required
@require_POST
def review_clear(request, pk):
    """Yorumunu sil: yazı (ve ona gelen yanıtlar, beğeniler) gider; izleme ve puan günlükte kalır."""
    review = get_object_or_404(Review, pk=pk, user=request.user)
    title = review.title
    with transaction.atomic():
        if is_viewing(review):
            review.comments.all().delete()
            review.likes.all().delete()
            review.text, review.spoiler = "", False
            review.save()
            messages.success(request, "Yorumun silindi. İzlemen ve puanın günlüğünde duruyor.")
        else:  # aynı izlemeye yazılmış ek yorum: yazısı gidince kaydın anlamı kalmaz
            review.delete()
            messages.success(request, "Yorumun silindi.")
    return redirect(title)


def is_viewing(review):
    """Bu kayıt bir izleme mi (filmin ilk kaydı, tekrar izleme ya da dizi kaydı), yoksa ek yorum mu?"""
    return Review.objects.filter(pk=review.pk).viewings().exists()


def viewing_entries(review):
    """İzlemeyi silince gidecek kayıtlar: filmde o izlemenin bütün kayıtları, dizide ve ek yorumda yalnız kendisi."""
    if review.title.is_series or not is_viewing(review):
        return Review.objects.filter(pk=review.pk)
    return viewing_of(review.user, review.title, review.pk)


def fix_first_viewing(user, title):
    """İlk izleme silinince sıradaki "tekrar" artık ilk izlemedir: tekrar işareti kalkar."""
    first = Review.objects.filter(user=user, title=title).order_by("pk").first()
    if first and first.rewatch:
        first.rewatch = False
        first.save(update_fields=["rewatch"])


def refresh_rating(user, title):
    """Kayıt silinince yapımın puanı en son kalan izlemenin puanı olur."""
    latest = Review.objects.filter(user=user, title=title).order_by("-pk").first()
    state = TitleState.objects.filter(user=user, title=title).first()
    if latest and state:
        state.rating = latest.rating
        state.save()
        sync_rating(user, title, state.rating)


@post_login_required
@require_POST
def comment_delete(request, pk):
    comment = get_object_or_404(Comment, pk=pk)
    if request.user not in (comment.user, comment.review.user):
        raise Http404
    review = comment.review
    comment.delete()
    if is_htmx(request):  # kartın altındaki yanıtlardan silindi: listeyi yerinde yenile
        return render_thread(request, review)
    return redirect(review)


@post_login_required
@require_POST
def like_review(request, pk):
    review = get_object_or_404(visible_reviews(Review.objects, request.user), pk=pk)
    like, created = ReviewLike.objects.get_or_create(user=request.user, review=review)
    if not created:
        like.delete()
    return render(request, "partials/like_button.html", {
        "url": request.path, "liked": created, "count": review.likes.count(), "pop": created,
        "big": request.POST.get("big") == "1",
    })


# ---------------------------------------------------------------- listeler

def lists_index(request):
    qs = lists_for(request.user).filter(item_count__gt=0)
    sort = request.GET.get("sirala", "populer")
    qs = qs.order_by("-updated_at") if sort == "yeni" else qs.order_by("-like_count", "-updated_at")
    page = Paginator(qs, 12).get_page(request.GET.get("sayfa"))
    return render(request, "core/lists_index.html", {"page": page, "sort": sort})


def list_detail(request, pk):
    lst = get_object_or_404(lists_for(request.user), pk=pk)
    items = lst.items.select_related("title")
    title_ids = [i.title_id for i in items]
    stats = {t.pk: t for t in Title.objects.with_stats().filter(pk__in=title_ids)}
    watched_ids = set()
    if request.user.is_authenticated:
        watched_ids = set(TitleState.objects.filter(user=request.user, watched=True, title_id__in=title_ids)
                          .values_list("title_id", flat=True))
    rows = [{"item": i, "title": stats[i.title_id]} for i in items]
    return render(request, "core/list_detail.html", {
        "lst": lst, "rows": rows,
        "watched_count": len(watched_ids), "watched_ids": watched_ids,
        "watched_pct": round(100 * len(watched_ids) / len(rows)) if rows else 0,
    })


@login_required
def list_create(request):
    form = ListForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        lst = form.save(commit=False)
        lst.user = request.user
        lst.save()
        add = request.POST.get("add")
        if add:
            title = Title.objects.filter(slug=add).first()
            if title:
                ListItem.objects.create(list=lst, title=title, position=0)
        messages.success(request, "Liste oluşturuldu! Şimdi yapım ekle 👇")
        return redirect("list_edit", pk=lst.pk)
    return render(request, "core/list_form.html", {"form": form, "add": request.GET.get("ekle", "")})


@login_required
def list_edit(request, pk):
    lst = get_object_or_404(UserList, pk=pk, user=request.user)
    form = ListForm(request.POST or None, instance=lst)
    if request.method == "POST" and form.is_valid():
        form.save()
        # Yalnızca bu listenin kalemleri, sayı olarak ve birer kez
        own = set(lst.items.values_list("pk", flat=True))
        order = []
        for item_id in request.POST.getlist("order")[:1000]:
            if item_id.isdigit() and int(item_id) in own and int(item_id) not in order:
                order.append(int(item_id))
                if len(order) == len(own):
                    break
        for pos, item_id in enumerate(order):
            ListItem.objects.filter(list=lst, pk=item_id).update(position=pos)
        messages.success(request, "Liste kaydedildi.")
        return redirect(lst)
    return render(request, "core/list_form.html", {"form": form, "lst": lst, "items": lst.items.select_related("title")})


@post_login_required
@require_POST
def list_delete(request, pk):
    lst = get_object_or_404(UserList, pk=pk, user=request.user)
    lst.delete()
    messages.success(request, "Liste silindi.")
    return redirect("profile", username=request.user.username)


@post_login_required
@require_POST
def list_add(request, pk):
    """Listeye yapım ekler / çıkarır. Yapım sayfasındaki menüden ve liste düzenleme ekranından çağrılır."""
    lst = get_object_or_404(UserList, pk=pk, user=request.user)
    remote = request.POST.get("tmdb", "")  # "film:123" biçiminde; yerelde olmayan yapımlar için
    if remote and ":" in remote and tmdb.enabled():
        kind, _, tmdb_id = remote.partition(":")
        if kind not in tmdb.PATH or not tmdb_id.isdigit():
            raise Http404
        title = Title.objects.filter(kind=kind, tmdb_id=int(tmdb_id)).first()
        if title is None:
            if not tmdb_import_allowed(request):
                return HttpResponse("Kısa sürede çok fazla yeni yapım ekledin. Biraz sonra yeniden dene.", status=429)
            try:
                title = tmdb.import_title(kind, int(tmdb_id))
            except tmdb.TMDBError:
                raise Http404
    else:
        title = get_object_or_404(Title, slug=request.POST.get("title"))
    item = ListItem.objects.filter(list=lst, title=title).first()
    if item:
        item.delete()
        msg = f"“{title.name}” listeden çıkarıldı."
    else:
        last = lst.items.order_by("-position").first()
        ListItem.objects.create(list=lst, title=title, position=(last.position + 1) if last else 0)
        msg = f"“{title.name}” → {lst.name}"
    lst.save()  # updated_at
    if request.POST.get("next") == "edit":
        return redirect("list_edit", pk=lst.pk)
    if is_htmx(request):
        resp = render_actions(request, title)
        resp["HX-Trigger"] = json.dumps({"toast": msg})
        return resp
    messages.success(request, msg)
    return redirect(title)


@post_login_required
@require_POST
def like_list(request, pk):
    lst = get_object_or_404(UserList.objects.exclude(user__in=hidden_users(request.user, "lists")), pk=pk)
    like, created = ListLike.objects.get_or_create(user=request.user, list=lst)
    if not created:
        like.delete()
    return render(request, "partials/like_button.html", {
        "url": request.path, "liked": created, "count": lst.likes.count(), "pop": created, "big": True,
    })


# ---------------------------------------------------------------- profil

PROFILE_TABS = {
    "": "Genel",
    "gunluk": "Günlük",
    "incelemeler": "İncelemeler",
    "izlediklerim": "İzlediklerim",
    "izleme-listesi": "İzleme Listesi",
    "listeler": "Listeler",
}


# Sekme çubuğunda görünmeyen, profildeki takipçi/takip sayılarından açılan sayfalar
FOLLOW_TABS = {"takipciler": "Takipçiler", "takip-edilenler": "Takip edilenler"}
PROFILE_TAB_SECTION = {"gunluk": "watched", "izlediklerim": "watched", "incelemeler": "reviews",
                       "izleme-listesi": "watchlist", "listeler": "lists",
                       "takipciler": "follows", "takip-edilenler": "follows"}


def profile(request, username, tab=""):
    person = get_object_or_404(User.objects.select_related("profile"), username=username)
    if tab not in PROFILE_TABS and tab not in FOLLOW_TABS:
        raise Http404
    hidden = person.profile.hidden_for(request.user)
    year_start = timezone.localdate().replace(month=1, day=1)
    ctx = {
        "person": person,
        "tab": tab,
        "tabs": PROFILE_TABS,
        "follow_tabs": FOLLOW_TABS,
        "hidden": hidden,
        "locked": PROFILE_TAB_SECTION.get(tab) in hidden,
        "locked_tabs": {t for t, sec in PROFILE_TAB_SECTION.items() if sec in hidden},
        "is_me": request.user == person,
        "not_me": request.user != person,  # kendi profilinde afişler soluklaşmaz
        "is_following": request.user.is_authenticated and Follow.objects.filter(follower=request.user, following=person).exists(),
        "stats": {
            "watched": None if "watched" in hidden else person.title_states.filter(watched=True).count(),
            "this_year": None if "watched" in hidden else
                         person.reviews.filter(watched_on__gte=year_start).values("title").distinct().count(),
            "reviews": None if "reviews" in hidden else person.reviews.exclude(text="").count(),
            "lists": None if "lists" in hidden else person.lists.count(),
            "followers": person.follower_set.count(),
            "following": person.following_set.count(),
        },
        "favorites": [] if "favorites" in hidden else favorites_with_rating(person),
    }
    st = ctx["stats"]
    # Profilin üstündeki sayılar: her biri ilgili sekmeyi açar. Gizli bölümün sayısı yerine kilit görünür
    # (takipçi/takip sayıları her zaman görünür, yalnız listeleri gizlenir).
    ctx["stat_links"] = [
        ("izlediklerim", st["this_year"], "bu yıl izlenen", False),
        ("incelemeler", st["reviews"], "inceleme", False),
        ("listeler", st["lists"], "liste", False),
        ("takipciler", st["followers"], "takipçi", "follows" in hidden),
        ("takip-edilenler", st["following"], "takip", "follows" in hidden),
    ]
    ctx["follow_stats"] = [("takipciler", ctx["stats"]["followers"], "takipçi", FOLLOW_TABS["takipciler"]),
                           ("takip-edilenler", ctx["stats"]["following"], "takip", FOLLOW_TABS["takip-edilenler"])]
    if ctx["locked"]:
        return render(request, "core/profile.html", ctx)

    if tab == "":
        # ek yorumlar birikmez; tekrar izlemeler ayrıca görünür
        if "watched" not in hidden:
            ctx["recent"] = reviews_for(request.user).filter(user=person).recently_watched()[:8]
            ctx["rating_spread"] = _rating_spread(person)
        if "reviews" not in hidden:
            ctx["recent_reviews"] = reviews_for(request.user).filter(user=person).exclude(text="")[:4]
    elif tab == "gunluk":
        # her izleme bir satır: aynı izlemeye yazılan ek yorumlar satır açmaz, satırda sayısı yazar
        diary = person.reviews.viewings().select_related("title").with_rewatch_no().order_by(F("watched_on").desc(nulls_last=True), "-created_at")
        page = Paginator(diary, 40).get_page(request.GET.get("sayfa"))
        page.object_list = rows = list(page.object_list)
        counts = viewing_review_counts(person, {r.title_id for r in rows})
        for r in rows:
            r.review_count = (1 if r.text else 0) if r.title.is_series else counts.get(r.pk, 0)
            if "reviews" in hidden:  # incelemeler gizliyse günlükte yorum sayısı ve bağlantısı da görünmez
                r.review_count = 0
        ctx["page"] = page
    elif tab == "incelemeler":
        ctx["page"] = Paginator(reviews_for(request.user).filter(user=person).exclude(text=""), 20).get_page(request.GET.get("sayfa"))
    elif tab == "izlediklerim":
        states = person.title_states.filter(watched=True).select_related("title").order_by("-updated_at")
        ctx["page"] = Paginator(states, 48).get_page(request.GET.get("sayfa"))
    elif tab == "izleme-listesi":
        ctx["page"] = Paginator(person.watchlist.select_related("title"), 48).get_page(request.GET.get("sayfa"))
    elif tab == "listeler":
        ctx["page"] = Paginator(lists_for(request.user).filter(user=person), 12).get_page(request.GET.get("sayfa"))
    elif tab in FOLLOW_TABS:
        ctx.update(follow_people(request, person, followers=(tab == "takipciler")))
    return render(request, "core/profile.html", ctx)


def follow_people(request, person, followers):
    """Takipçiler ya da takip edilenler, en yeni takip önce. Takip bilgilerini gizleyenler başkalarının
    listelerinde de görünmez (kendi listende herkesi görürsün)."""
    if followers:
        rows = Follow.objects.filter(following=person).select_related("follower__profile")
        key, total = "follower", person.follower_set.count()
    else:
        rows = Follow.objects.filter(follower=person).select_related("following__profile")
        key, total = "following", person.following_set.count()
    if request.user != person:
        rows = rows.exclude(**{f"{key}__in": hidden_users(request.user, "follows")})
    page = Paginator(rows.order_by("-created_at", "-pk"), 30).get_page(request.GET.get("sayfa"))
    people = [getattr(f, key) for f in page.object_list]
    if request.user.is_authenticated:
        mine = set(request.user.following_set.filter(following__in=people).values_list("following_id", flat=True))
        for u in people:
            u.followed_by_me = u.pk in mine
    return {"page": page, "people": people, "unlisted": max(0, total - page.paginator.count)}


def _rating_spread(person):
    raw = dict(person.title_states.filter(rating__isnull=False).values_list("rating").annotate(c=Count("pk")).values_list("rating", "c"))
    top = max(raw.values(), default=0) or 1
    return [{"v": v, "c": raw.get(v, 0), "pct": round(100 * raw.get(v, 0) / top)} for v in range(1, 11)]


@post_login_required
@require_POST
def toggle_follow(request, username):
    person = get_object_or_404(User, username=username)
    if person != request.user:
        f, created = Follow.objects.get_or_create(follower=request.user, following=person)
        if not created:
            f.delete()
    if is_htmx(request):  # takipçi listelerindeki düğme yerinde değişir
        person.followed_by_me = Follow.objects.filter(follower=request.user, following=person).exists()
        return render(request, "partials/follow_button.html", {"u": person})
    return redirect("profile", username=username)


@login_required
def settings_view(request):
    form = ProfileForm(request.POST or None, request.FILES or None, instance=request.user.profile)
    account_form = AccountForm(request.POST or None, instance=request.user)
    if request.method == "POST":
        if form.is_valid() and account_form.is_valid():
            form.save()
            account_form.save()
            messages.success(request, "Ayarların kaydedildi.")
            return redirect("settings")
        return render_settings(request, form, account_form, status=400)
    return render_settings(request, form, account_form)


SETTINGS_SECTIONS = [("profil", "Profil"), ("gizlilik", "Gizlilik"), ("hesap", "Hesap"),
                     ("baglantilar", "Bağlantılar"), ("hesap-sil", "Hesabı sil")]


def render_settings(request, form=None, account_form=None, delete_form=None, status=200):
    return render(request, "core/settings.html", {
        "form": form or ProfileForm(instance=request.user.profile),
        "account_form": account_form or AccountForm(instance=request.user),
        "delete_form": delete_form or DeleteAccountForm(user=request.user),
        "sections": SETTINGS_SECTIONS,
        "google": getattr(request.user, "google", None),
        "google_ready": bool(settings.GOOGLE_CLIENT_ID and settings.GOOGLE_CLIENT_SECRET),
    }, status=status)


DELETE_LIMIT, DELETE_WINDOW = 5, 15 * 60


@post_login_required
@require_POST
def delete_account(request):
    """Hesabı ve ona bağlı her şeyi (profil, kayıtlar, incelemeler, yanıtlar, beğeniler, listeler, takipler) kalıcı olarak siler."""
    user = request.user
    if user.is_staff or user.is_superuser:
        messages.error(request, "Yönetici hesapları buradan silinemez.")
        return redirect("settings")
    key = f"hesap-sil:{user.pk}"
    form = DeleteAccountForm(request.POST, user=user)
    if throttle.blocked(key, DELETE_LIMIT):
        form.is_valid()
        form.errors.clear()
        form.add_error("confirm", "Çok fazla hatalı deneme yapıldı. 15 dakika sonra yeniden dene.")
        return render_settings(request, delete_form=form, status=429)
    if not form.is_valid():
        throttle.hit(key, DELETE_WINDOW)
        return render_settings(request, delete_form=form, status=400)
    with transaction.atomic():
        logout(request)
        user.delete()
    messages.success(request, "Hesabın ve tüm verilerin silindi. Görüşmek üzere!")
    return redirect("home")


LEGAL_PAGES = [  # (url adı, menü etiketi, şablon)
    ("legal_terms", "Kullanım Koşulları", "kosullar"),
    ("legal_privacy", "Gizlilik Politikası", "gizlilik"),
    ("legal_kvkk", "KVKK Aydınlatma Metni", "kvkk"),
    ("legal_cookies", "Çerez Politikası", "cerezler"),
]
LEGAL_UPDATED = date(2026, 12, 9)  # metinlerden biri değişince güncelle


def legal(request, page):
    """Yasal metinler (koşullar, gizlilik, KVKK, çerezler)."""
    entry = next((e for e in LEGAL_PAGES if e[0] == page), None)
    if entry is None:
        raise Http404
    return render(request, f"legal/{entry[2]}.html", {
        "page_title": entry[1],
        "current": page,
        "legal_pages": [(name, label) for name, label, _ in LEGAL_PAGES],
        "updated": LEGAL_UPDATED,
        "controller": settings.DATA_CONTROLLER,
        "contact_email": settings.CONTACT_EMAIL,
    })


def about(request):
    return render(request, "core/about.html", {
        "contact_email": settings.CONTACT_EMAIL,
        "title_count": Title.objects.count(),
    })


# ---------------------------------------------------------------- hesap

SIGNUP_LIMIT, SIGNUP_WINDOW = 5, 60 * 60
LOGIN_USER_LIMIT, LOGIN_IP_LIMIT, LOGIN_WINDOW = 10, 30, 15 * 60


class LoginView(auth_views.LoginView):
    """Giriş (e-posta ile): aynı hesaba 15 dakikada 10, aynı bağlantıdan 30 hatalı denemeden sonra bekletir."""
    redirect_authenticated_user = True
    authentication_form = LoginForm

    def get_redirect_url(self):
        url = super().get_redirect_url()
        if url:
            parts = urlsplit(url)
            path = safe_after_login(parts.path)
            url = path + (f"?{parts.query}" if parts.query and path == parts.path else "")
        return url

    def post(self, request, *args, **kwargs):
        ip = throttle.client_ip(request)
        username = (request.POST.get("username") or "").strip().lower()[:254]
        owner = user_for_email(username)  # e-postayla ya da kullanıcı adıyla denense de aynı sayaç
        if owner:
            username = owner.username.lower()
        keys = [(f"giris-ad:{username}", LOGIN_USER_LIMIT), (f"giris-ip:{ip}", LOGIN_IP_LIMIT)]
        if any(throttle.blocked(k, limit) for k, limit in keys):
            form = self.get_form()
            form.is_valid()
            form.errors.clear()
            form.add_error(None, "Çok fazla hatalı deneme yapıldı. 15 dakika sonra yeniden dene.")
            return self.render_to_response(self.get_context_data(form=form), status=429)
        response = super().post(request, *args, **kwargs)
        if response.status_code == 200:  # form geri döndü: hatalı deneme
            for k, _ in keys:
                throttle.hit(k, LOGIN_WINDOW)
        return response


SHARE_SIZES = {"w780", "w500"}
SHARE_CACHE = settings.BASE_DIR / "cache" / "share"


def share_image(request, size, name):
    """Paylaşım önizlemesi görseli fivie'nin kendi adresinden: WhatsApp gibi uygulamalar başka alan adındaki görseli bazen çekemiyor.
    Görsel TMDB'den bir kez alınır ve diskte saklanır."""
    import re
    import urllib.request
    if size not in SHARE_SIZES or not re.fullmatch(r"[A-Za-z0-9_-]{5,64}\.jpg", name):
        raise Http404
    path = SHARE_CACHE / size / name
    if path.exists():
        data = path.read_bytes()
    else:
        req = urllib.request.Request(f"https://image.tmdb.org/t/p/{size}/{name}", headers={"User-Agent": "fivie"})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                if r.headers.get_content_type() != "image/jpeg":
                    raise Http404
                data = r.read(2_000_000)
        except OSError:
            raise Http404
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    resp = HttpResponse(data, content_type="image/jpeg")
    resp["Cache-Control"] = "public, max-age=604800"
    return resp


def not_found(request, exception=None):
    """fivie görünümünde 404 sayfası; arama kutusu linkteki kelimelerle dolu gelir (ör. /y/breaking-bad-2007/ → "breaking bad")."""
    import re
    last = [p for p in request.path.split("/") if p][-1:] or [""]
    guess = " ".join(w for w in re.split(r"[-_]+", last[0]) if w and not re.fullmatch(r"\d{4}", w))[:80]
    return render(request, "404.html", {"guess": guess}, status=404)


MENTION_LIMIT = 6


@login_required
def mention_search(request):
    """Yanıtlarda @ ile kişi etiketlemek için öneriler (JSON).
    Önce o incelemenin sahibi ve yanıt yazanlar, sonra takip ettiklerin, sonra diğerleri."""
    q = request.GET.get("q", "").strip().lstrip("@")[:30]
    near = []  # bu sohbette olanlar, sırayla
    review_pk = request.GET.get("inceleme", "")
    if review_pk.isdigit():
        review = Review.objects.filter(pk=int(review_pk)).only("user_id").first()
        if review:
            near = [review.user_id] + list(
                Comment.objects.filter(review_id=review.pk).order_by("-created_at").values_list("user_id", flat=True))
    following = set(request.user.following_set.values_list("following_id", flat=True))
    people = User.objects.select_related("profile").exclude(pk=request.user.pk).filter(is_active=True)
    if q:
        people = people.filter(Q(username__istartswith=q) | Q(profile__display_name__icontains=q))
    else:  # yalnız "@" yazıldı: sohbettekiler ve takip edilenler
        people = people.filter(pk__in=set(near) | following)
    candidates = list(people[:40])

    def rank(u):
        in_thread = near.index(u.pk) if u.pk in near else len(near) + 1
        starts = not u.username.lower().startswith(q.lower()) if q else False
        return (in_thread, u.pk not in following, starts, u.username.lower())
    out = []
    for u in sorted(candidates, key=rank)[:MENTION_LIMIT]:
        out.append({"username": u.username, "name": u.profile.name, "initial": u.profile.name[:1].upper(),
                    "hue": u.profile.hue, "here": u.pk in near,
                    "avatar": u.profile.avatar.url if u.profile.avatar else ""})
    return JsonResponse({"results": out})


# ---------------------------------------------------------------- izleme ikizi

def twin(request):
    """İzleme İkizini Bul: 5 yapım seç, kara delik, dünyada tarama, ikiz bulundu (efektler twin.js'te)."""
    data = {"picks": twin_lib.PICKS, "watched": [], "rain": [],
            "find": reverse("twin_find"), "save": reverse("twin_save"), "csrf": get_token(request)}
    if request.user.is_authenticated:
        data["watched"] = twin_lib.watched_titles(request.user)
        if len(data["watched"]) >= twin_lib.PICKS:
            urls = Title.objects.exclude(poster_url="").order_by("-popularity").values_list("poster_url", flat=True)[:40]
            data["rain"] = [twin_lib.poster(u, "w154") for u in urls]
    return render(request, "core/twin.html", {
        "twin_data": data, "picks": twin_lib.PICKS, "watched_count": len(data["watched"]),
    })


def _ids(request, limit):
    try:
        return list(dict.fromkeys(int(i) for i in request.POST.getlist("ids")))[:limit]
    except ValueError:
        return []


@post_login_required
@require_POST
def twin_find(request):
    """Seçilen 5 yapıma göre ikizin yeri (rastgele il/ilçe) ve 3 öneri."""
    ids = _ids(request, twin_lib.PICKS + 1)
    if len(ids) != twin_lib.PICKS:
        return JsonResponse({"error": f"Tam {twin_lib.PICKS} yapım seçmelisin."}, status=400)
    picks = list(Title.objects.filter(id__in=ids, states__user=request.user, states__watched=True)
                 .prefetch_related("genres"))
    if len(picks) != twin_lib.PICKS:
        return JsonResponse({"error": "Yalnız izlediklerinin arasından seçebilirsin."}, status=400)
    if throttle.over(f"ikiz:{request.user.pk}", 60, 3600):
        return JsonResponse({"error": "Çok sık denedin, biraz sonra yeniden dene."}, status=429)
    rng = twin_lib.seeded_random(request.user.pk, ids)
    place = twin_lib.pick_place(rng)
    recs = twin_lib.recommend(request.user, picks, rng)
    prefetch_related_objects(recs, "genres")
    return JsonResponse({"place": place, "recs": [twin_lib.rec_json(t) for t in recs]})


@post_login_required
@require_POST
def twin_save(request):
    """Önerileri izleyeceklerine ekler (remove=1 ile çıkarır). İzlediği bir yapım eklenmez."""
    titles = list(Title.objects.filter(id__in=_ids(request, 10)))
    if request.POST.get("remove") == "1":
        WatchlistItem.objects.filter(user=request.user, title__in=titles).delete()
        return JsonResponse({"saved": [], "removed": [t.id for t in titles]})
    seen = twin_lib.seen_ids(request.user) - set(
        WatchlistItem.objects.filter(user=request.user, title__in=titles).values_list("title_id", flat=True))
    saved = []
    for t in titles:
        if t.id in seen:
            continue
        WatchlistItem.objects.get_or_create(user=request.user, title=t)
        saved.append(t.id)
    return JsonResponse({"saved": saved})

