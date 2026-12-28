import re
from django import template
from django.urls import reverse
from django.utils.html import conditional_escape, format_html
from django.utils.safestring import mark_safe

register = template.Library()


@register.inclusion_tag("partials/og_image.html", takes_context=True)
def og_image(context, title=None, url=""):
    """Paylaşım önizlemesinin görseli: yapımın yatay arka planı, yoksa afişi.
    Görsel fivie'nin kendi adresinden verilir (bkz. views.share_image)."""
    from ..context_processors import share_image
    w, h = 780, 439
    if title is not None:
        if title.backdrop_url:
            url = share_image(title.backdrop_url)
        elif title.poster_url:
            url, w, h = title.poster_url, 500, 750
    if not url:
        return {}
    m = re.match(r"https://image\.tmdb\.org/t/p/(w780|w500)/([A-Za-z0-9_-]+\.jpg)$", url)
    request = context.get("request")
    if m and request is not None:
        url = request.build_absolute_uri(reverse("share_image", args=m.groups()))
    return {"url": url, "w": w, "h": h}


@register.simple_tag
def asset(path):
    """Statik dosya adresi + değişince değişen sürüm (?v=…): tarayıcı eski CSS/JS'yi önbellekten kullanmasın."""
    from pathlib import Path as _P
    from django.templatetags.static import static
    f = _P(__file__).resolve().parent.parent / "static" / path
    try:
        version = int(f.stat().st_mtime)
    except OSError:
        return static(path)
    return f"{static(path)}?v={version}"


MENTION_RE = re.compile(r"(?<![\w@])@([A-Za-z0-9_.+-]{1,150})")


@register.filter(needs_autoescape=True)
def mentions(text, autoescape=True):
    """Yanıttaki @kullanici_adi etiketlerini kişinin görünen adıyla profil linkine çevirir.
    Var olmayan adlar düz yazı kalır; metnin geri kalanı kaçışlanır."""
    from django.contrib.auth import get_user_model
    from django.db.models.functions import Lower
    text = str(text or "")
    found = [(m, m.group(1).rstrip(".")) for m in MENTION_RE.finditer(text)]
    if not found:
        return conditional_escape(text)
    wanted = {name.lower() for _, name in found if name}
    users = {u.lname: u for u in get_user_model().objects.select_related("profile")
             .annotate(lname=Lower("username")).filter(lname__in=wanted)}
    out, last = [], 0
    for m, name in found:
        user = users.get(name.lower())
        if not user:
            continue
        out.append(conditional_escape(text[last:m.start()]))
        out.append(format_html('<a href="{}" class="mention" title="@{}">@{}</a>',
                               reverse("profile", args=[user.username]), user.username, user.profile.name))
        last = m.start() + 1 + len(name)  # adın sonundaki nokta yazıda kalsın
    out.append(conditional_escape(text[last:]))
    return mark_safe("".join(str(x) for x in out))


@register.filter
def isodate(value):
    """Tarihi takvim için YYYY-AA-GG yazar. Form geri döndüğünde değer zaten metin olabilir."""
    import datetime
    if isinstance(value, datetime.date):
        return value.isoformat()
    value = str(value or "")
    return value if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value) else ""


@register.filter
def stars(rating):
    """1–10 arası puanı ★★★½ biçiminde yazar."""
    if not rating:
        return ""
    rating = int(rating)
    return "★" * (rating // 2) + ("½" if rating % 2 else "")


@register.filter
def avg5(value):
    """Ortalama 1–10 puanı 5 üzerinden ondalıklı sayıya çevirir."""
    if value is None:
        return None
    return round(value / 2, 1)


def watched_ids(request):
    """Giriş yapan kullanıcının izlediği yapımlar; istek başına bir kez sorgulanır."""
    if request is None or not request.user.is_authenticated:
        return frozenset()
    if not hasattr(request, "_watched_ids"):
        from core.models import TitleState
        request._watched_ids = frozenset(
            TitleState.objects.filter(user=request.user, watched=True).values_list("title_id", flat=True)
        )
    return request._watched_ids


@register.inclusion_tag("partials/poster.html", takes_context=True)
def poster(context, title, size="md", link=True, dim=True):
    """Afiş. dim=True iken izleyenin izlediği yapımlar soluk görünür."""
    watched = dim and title.pk is not None and title.pk in watched_ids(context.get("request"))
    return {"t": title, "size": size, "link": link, "watched": watched}


@register.simple_tag
def avatar(user, size="h-10 w-10 text-base"):
    profile = getattr(user, "profile", None)
    name = profile.name if profile else user.username
    hue = profile.hue if profile else 20
    if profile and profile.avatar:
        return format_html(
            '<img src="{}" alt="{}" loading="lazy" decoding="async" '
            'class="{} inline-block shrink-0 rounded-full object-cover ring-2 ring-black/40 bg-zinc-800">',
            profile.avatar.url, name, size,
        )
    return format_html(
        '<span class="{} inline-flex shrink-0 items-center justify-center rounded-full font-bold text-white ring-2 ring-black/40" '
        'style="background:linear-gradient(135deg,hsl({},80%,55%),hsl({},80%,40%))">{}</span>',
        size, hue, (hue + 50) % 360, name[:1].upper(),
    )
