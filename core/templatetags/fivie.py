from django import template
from django.utils.html import format_html

register = template.Library()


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


@register.inclusion_tag("partials/poster.html")
def poster(title, size="md", link=True):
    return {"t": title, "size": size, "link": link}


@register.simple_tag
def avatar(user, size="h-10 w-10 text-base"):
    profile = getattr(user, "profile", None)
    name = profile.name if profile else user.username
    hue = profile.hue if profile else 20
    return format_html(
        '<span class="{} inline-flex shrink-0 items-center justify-center rounded-full font-bold text-white ring-2 ring-black/40" '
        'style="background:linear-gradient(135deg,hsl({},80%,55%),hsl({},80%,40%))">{}</span>',
        size, hue, (hue + 50) % 360, name[:1].upper(),
    )
