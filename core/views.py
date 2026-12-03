import json
from datetime import timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model, login
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Count, Exists, F, OuterRef, Prefetch, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import tmdb
from .forms import CommentForm, ListForm, ProfileForm, ReviewForm, SignupForm
from .models import (
    Comment, Favorite, Follow, Genre, ListItem, ListLike, Review, ReviewLike, Title,
    TitleState, UserList, WatchlistItem, tr_normalize,
)

User = get_user_model()


# ---------------------------------------------------------------- yardımcılar

def is_htmx(request):
    return request.headers.get("HX-Request") == "true"


def reviews_for(user):
    qs = Review.objects.select_related("user__profile", "title").annotate(
        like_count=Count("likes", distinct=True),
        comment_count=Count("comments", distinct=True),
    ).order_by("-created_at")
    if user.is_authenticated:
        qs = qs.annotate(liked=Exists(ReviewLike.objects.filter(review=OuterRef("pk"), user=user)))
    return qs


def lists_for(user):
    qs = UserList.objects.select_related("user__profile").annotate(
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
    return ctx


def render_actions(request, title):
    return render(request, "partials/title_actions.html", title_context(request, title))


def get_state(user, title):
    return TitleState.objects.get_or_create(user=user, title=title)[0]


# ---------------------------------------------------------------- vitrin

def home(request):
    since = timezone.now() - timedelta(days=30)
    trending = (
        Title.objects.with_stats()
        .filter(reviews__created_at__gte=since)
        .annotate(buzz=Count("reviews", distinct=True))
        .order_by("-buzz", "-avg_rating")[:14]
    )
    popular_now = Title.objects.with_stats().filter(popularity__gt=0).exclude(poster_url="").order_by("-popularity")[:16]
    rated = Title.objects.with_stats().filter(pk__in=TitleState.objects.filter(rating__isnull=False).values("title"))
    top_rated = rated.filter(rating_count__gte=2).order_by("-avg_rating")[:14]
    top_series = rated.filter(kind=Title.SERIES, rating_count__gte=2).order_by("-avg_rating")[:7]
    popular_reviews = reviews_for(request.user).exclude(text="").order_by("-like_count", "-created_at")[:6]
    featured_lists = lists_for(request.user).order_by("-like_count", "-updated_at")[:4]

    feed = None
    if request.user.is_authenticated:
        following = request.user.following_set.values("following")
        if following:
            feed = reviews_for(request.user).filter(user__in=following)[:10]

    return render(request, "core/home.html", {
        "trending": trending,
        "popular_now": popular_now,
        "top_rated": top_rated,
        "top_series": top_series,
        "popular_reviews": popular_reviews,
        "featured_lists": featured_lists,
        "feed": feed,
        "counts": {
            "titles": Title.objects.count(),
            "reviews": Review.objects.exclude(text="").count(),
            "users": User.objects.count(),
        },
    })


SORTS = {
    "populer": ("Popüler", None),
    "topluluk": ("fivie'de çok izlenen", None),
    "puan": ("En yüksek puan", None),
    "yeni": ("En yeni", "-year"),
    "eski": ("En eski", "year"),
    "az": ("A → Z", "name"),
}


def browse(request, kind=None):
    if kind not in (None, Title.FILM, Title.SERIES):
        raise Http404
    qs = Title.objects.with_stats()
    if kind:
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
    return render(request, "core/browse.html", {
        "kind": kind,
        "page": page,
        "genres": Genre.objects.all(),
        "genre": genre,
        "sort": sort,
        "sorts": {k: v[0] for k, v in SORTS.items()},
    })


def search(request):
    q = request.GET.get("q", "").strip()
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
    list_pk = request.GET.get("liste")
    if is_htmx(request) and list_pk and request.user.is_authenticated:
        lst = get_object_or_404(UserList, pk=list_pk, user=request.user)
        return render(request, "partials/list_add_results.html", {
            "q": q, "titles": titles[:8], "list_pk": lst.pk,
            "remote": tmdb.remote_results(q, titles[:8], limit=6) if q else [],
            "in_list": set(lst.items.values_list("title_id", flat=True)),
        })
    if is_htmx(request):
        remote = tmdb.remote_results(q, titles[:6], limit=max(2, 7 - len(titles[:6]))) if q else []
        return render(request, "partials/search_results.html",
                      {"q": q, "titles": titles[:6], "users": users[:3], "remote": remote, "quick": True})
    remote = tmdb.remote_results(q, titles, limit=18) if q else []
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
    try:
        return redirect(tmdb.import_title(kind, tmdb_id))
    except tmdb.TMDBNotFound:
        raise Http404
    except tmdb.TMDBError:
        messages.error(request, "TMDB'ye şu an ulaşılamıyor, birazdan tekrar dene.")
        return redirect("home")


# ---------------------------------------------------------------- yapım sayfası

def title_detail(request, slug):
    base = get_object_or_404(Title, slug=slug)
    if base.tmdb_id and tmdb.is_stale(base):
        tmdb.enrich(base)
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
    ctx.update({
        "popular_reviews": reviews.exclude(text="").order_by("-like_count", "-created_at")[:8],
        "recent_reviews": reviews.exclude(text="").order_by("-created_at")[:8],
        "friends_reviews": friends_reviews,
        "histogram": histogram,
        "watch_count": TitleState.objects.filter(title=title, watched=True).count(),
        "watchlist_count": title.watchlisted.count(),
        "fav_count": title.favorited.count(),
        "in_lists": lists_for(request.user).filter(items__title=title).order_by("-like_count")[:4],
        "similar": Title.objects.with_stats().filter(genres__in=title.genres.all()).exclude(pk=title.pk)
                   .annotate(shared=Count("genres", distinct=True)).order_by("-shared", "-avg_rating")[:7],
        "review_form": ReviewForm(initial={"watched_on": timezone.localdate(), "rating": (ctx["state"].rating if ctx["state"] else None)}),
    })
    return render(request, "core/title_detail.html", ctx)


@login_required
@require_POST
def rate(request, slug):
    title = get_object_or_404(Title, slug=slug)
    try:
        value = int(request.POST.get("rating", 0))
    except ValueError:
        value = 0
    state = get_state(request.user, title)
    if 1 <= value <= 10 and value != state.rating:
        state.rating, state.watched = value, True
    else:  # aynı yıldıza tekrar basmak puanı kaldırır
        state.rating = None
    state.save()
    if state.watched:
        WatchlistItem.objects.filter(user=request.user, title=title).delete()
    return render_actions(request, title)


@login_required
@require_POST
def toggle_watched(request, slug):
    title = get_object_or_404(Title, slug=slug)
    state = get_state(request.user, title)
    state.watched = not state.watched
    if not state.watched:
        state.rating = None
    else:
        WatchlistItem.objects.filter(user=request.user, title=title).delete()
    state.save()
    return render_actions(request, title)


@login_required
@require_POST
def toggle_watchlist(request, slug):
    title = get_object_or_404(Title, slug=slug)
    item, created = WatchlistItem.objects.get_or_create(user=request.user, title=title)
    if not created:
        item.delete()
    return render_actions(request, title)


@login_required
@require_POST
def toggle_favorite(request, slug):
    title = get_object_or_404(Title, slug=slug)
    fav, created = Favorite.objects.get_or_create(user=request.user, title=title)
    if not created:
        fav.delete()
    return render_actions(request, title)


# ---------------------------------------------------------------- incelemeler / günlük

@login_required
@require_POST
def review_create(request, slug):
    title = get_object_or_404(Title, slug=slug)
    form = ReviewForm(request.POST)
    if form.is_valid():
        review = form.save(commit=False)
        review.user, review.title = request.user, title
        state = get_state(request.user, title)
        if not review.rating:  # yıldız seçilmediyse mevcut puanı günlüğe işle
            review.rating = state.rating
        review.save()
        state.watched = True
        if review.rating:
            state.rating = review.rating
        state.save()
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
            Comment.objects.create(user=request.user, review=review, text=form.cleaned_data["text"])
            messages.success(request, "Yorumun eklendi.")
            return redirect(review)
    return render(request, "core/review_detail.html", {
        "review": review,
        "comments": review.comments.select_related("user__profile"),
        "form": form,
        "likers": User.objects.filter(review_likes__review=review).select_related("profile")[:12],
    })


@login_required
def review_edit(request, pk):
    review = get_object_or_404(Review, pk=pk, user=request.user)
    form = ReviewForm(request.POST or None, instance=review)
    if request.method == "POST" and form.is_valid():
        form.save()
        if review.rating:
            state = get_state(request.user, review.title)
            state.rating, state.watched = review.rating, True
            state.save()
        messages.success(request, "Güncellendi.")
        return redirect(review)
    return render(request, "core/review_form.html", {"form": form, "review": review, "title": review.title})


@login_required
@require_POST
def review_delete(request, pk):
    review = get_object_or_404(Review, pk=pk, user=request.user)
    title = review.title
    review.delete()
    messages.success(request, "Kayıt silindi.")
    return redirect(title)


@login_required
@require_POST
def comment_delete(request, pk):
    comment = get_object_or_404(Comment, pk=pk)
    if request.user not in (comment.user, comment.review.user):
        raise Http404
    review = comment.review
    comment.delete()
    return redirect(review)


@login_required
@require_POST
def like_review(request, pk):
    review = get_object_or_404(Review, pk=pk)
    like, created = ReviewLike.objects.get_or_create(user=request.user, review=review)
    if not created:
        like.delete()
    return render(request, "partials/like_button.html", {
        "url": request.path, "liked": created, "count": review.likes.count(), "pop": created,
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
        order = request.POST.getlist("order")
        for pos, item_id in enumerate(order):
            ListItem.objects.filter(list=lst, pk=item_id).update(position=pos)
        messages.success(request, "Liste kaydedildi.")
        return redirect(lst)
    return render(request, "core/list_form.html", {"form": form, "lst": lst, "items": lst.items.select_related("title")})


@login_required
@require_POST
def list_delete(request, pk):
    lst = get_object_or_404(UserList, pk=pk, user=request.user)
    lst.delete()
    messages.success(request, "Liste silindi.")
    return redirect("profile", username=request.user.username)


@login_required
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


@login_required
@require_POST
def like_list(request, pk):
    lst = get_object_or_404(UserList, pk=pk)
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


def profile(request, username, tab=""):
    person = get_object_or_404(User.objects.select_related("profile"), username=username)
    if tab not in PROFILE_TABS:
        raise Http404
    year_start = timezone.localdate().replace(month=1, day=1)
    ctx = {
        "person": person,
        "tab": tab,
        "tabs": PROFILE_TABS,
        "is_me": request.user == person,
        "is_following": request.user.is_authenticated and Follow.objects.filter(follower=request.user, following=person).exists(),
        "stats": {
            "watched": person.title_states.filter(watched=True).count(),
            "this_year": person.reviews.filter(watched_on__gte=year_start).values("title").distinct().count(),
            "lists": person.lists.count(),
            "followers": person.follower_set.count(),
            "following": person.following_set.count(),
        },
        "favorites": [f.title for f in person.favorites.select_related("title")],
    }

    if tab == "":
        ctx["recent"] = reviews_for(request.user).filter(user=person)[:8]
        ctx["recent_reviews"] = reviews_for(request.user).filter(user=person).exclude(text="")[:4]
        ctx["rating_spread"] = _rating_spread(person)
    elif tab == "gunluk":
        ctx["page"] = Paginator(person.reviews.select_related("title").order_by("-watched_on", "-created_at"), 40).get_page(request.GET.get("sayfa"))
    elif tab == "incelemeler":
        ctx["page"] = Paginator(reviews_for(request.user).filter(user=person).exclude(text=""), 20).get_page(request.GET.get("sayfa"))
    elif tab == "izlediklerim":
        states = person.title_states.filter(watched=True).select_related("title").order_by("-updated_at")
        ctx["page"] = Paginator(states, 48).get_page(request.GET.get("sayfa"))
    elif tab == "izleme-listesi":
        ctx["page"] = Paginator(person.watchlist.select_related("title"), 48).get_page(request.GET.get("sayfa"))
    elif tab == "listeler":
        ctx["page"] = Paginator(lists_for(request.user).filter(user=person), 12).get_page(request.GET.get("sayfa"))
    return render(request, "core/profile.html", ctx)


def _rating_spread(person):
    raw = dict(person.title_states.filter(rating__isnull=False).values_list("rating").annotate(c=Count("pk")).values_list("rating", "c"))
    top = max(raw.values(), default=0) or 1
    return [{"v": v, "c": raw.get(v, 0), "pct": round(100 * raw.get(v, 0) / top)} for v in range(1, 11)]


@login_required
@require_POST
def toggle_follow(request, username):
    person = get_object_or_404(User, username=username)
    if person != request.user:
        f, created = Follow.objects.get_or_create(follower=request.user, following=person)
        if not created:
            f.delete()
    return redirect("profile", username=username)


@login_required
def settings_view(request):
    form = ProfileForm(request.POST or None, instance=request.user.profile)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Profilin güncellendi.")
        return redirect("profile", username=request.user.username)
    return render(request, "core/settings.html", {"form": form})


def about(request):
    return render(request, "core/about.html", {
        "contact_email": settings.CONTACT_EMAIL,
        "title_count": Title.objects.count(),
    })


# ---------------------------------------------------------------- hesap

def signup(request):
    if request.user.is_authenticated:
        return redirect("home")
    form = SignupForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        login(request, user)
        messages.success(request, f"Aramıza hoş geldin, {user.username}! 🍿 İlk puanını vermeye ne dersin?")
        return redirect("home")
    return render(request, "registration/signup.html", {"form": form})
