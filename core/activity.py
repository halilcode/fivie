"""Ana sayfadaki izleme takvimi: günlük kayıtlarından gün gün film, bölüm ve dakika."""
from datetime import timedelta

from django.db.models import Q
from django.utils import timezone

from .models import Review, Title

# Süresi bilinmeyen yapımlar için tahmini dakika
FILM_MINUTES = 110
EPISODE_MINUTES = 45

MONTHS = ["Oca", "Şub", "Mar", "Nis", "May", "Haz", "Tem", "Ağu", "Eyl", "Eki", "Kas", "Ara"]
MONTHS_LONG = ["Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık"]
WEEKDAYS = ["Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar"]


def level(minutes):
    """Isı haritası kademesi (0–4): bir günde izlenen dakikaya göre."""
    if not minutes:
        return 0
    if minutes <= 60:
        return 1
    if minutes <= 150:
        return 2
    if minutes <= 300:
        return 3
    return 4


def day_label(d):
    return f"{d.day} {MONTHS_LONG[d.month - 1]} {WEEKDAYS[d.weekday()]}"


def summary(films, episodes, minutes):
    """Ör. "2 film · 260 dk", "3 dizi · 135 dk", "3 film, 5 dizi · 555 dk". Dizi sayısı izlenen bölüm sayısıdır.
    Sıfır olan kısım yazılmaz."""
    parts = [f"{films} film" if films else "", f"{episodes} dizi" if episodes else ""]
    watched = ", ".join(p for p in parts if p)
    if not watched:
        return "Bir şey izlemedin"
    return f"{watched} · {minutes:,} dk".replace(f"{minutes:,}", f"{minutes:,}".replace(",", "."))


def watch_activity(user, weeks=53, today=None):
    today = today or timezone.localdate()
    start = today - timedelta(days=today.weekday(), weeks=weeks - 1)  # en eski haftanın pazartesisi

    entries = (
        Review.objects.filter(user=user).viewings()  # aynı izlemeye yazılan ek yorumlar dakikayı şişirmesin
        .filter(Q(watched_on__range=(start, today)) | Q(watched_on__isnull=True, created_at__date__gte=start))
        .select_related("title")
        .order_by("created_at")
    )
    days, estimated = {}, False
    for r in entries:
        d = r.watched_on or timezone.localdate(r.created_at)
        if d > today:
            continue
        day = days.setdefault(d, {"films": 0, "episodes": 0, "minutes": 0, "names": []})
        if r.title.kind == Title.SERIES:
            day["episodes"] += 1  # her dizi kaydı bir dizi sayılır
            # Süre tahmini: eski kayıtlarda bölüm sayısı varsa o kadar bölüm
            day["minutes"] += (r.episodes or 1) * (r.title.runtime or EPISODE_MINUTES)
        else:
            day["films"] += 1
            day["minutes"] += r.title.runtime or FILM_MINUTES
        estimated = estimated or not r.title.runtime
        if r.title.name not in day["names"]:
            day["names"].append(r.title.name)

    grid, months, prev_month = [], [], None
    for w in range(weeks):
        week = []
        for i in range(7):
            d = start + timedelta(weeks=w, days=i)
            info = days.get(d, {"films": 0, "episodes": 0, "minutes": 0, "names": []})
            week.append({
                "date": d.isoformat(),
                "future": d > today,
                "today": d == today,
                "level": level(info["minutes"]),
                "label": day_label(d),
                "text": summary(info["films"], info["episodes"], info["minutes"]),
                "names": ", ".join(info["names"][:4]) + (f" ve {len(info['names']) - 4} yapım daha" if len(info["names"]) > 4 else ""),
            })
        grid.append(week)
        first = start + timedelta(weeks=w)
        months.append(MONTHS[first.month - 1] if first.month != prev_month and w else "")
        prev_month = first.month

    totals = {k: sum(v[k] for v in days.values()) for k in ("films", "episodes", "minutes")}
    week_start = today - timedelta(days=today.weekday())
    this_week = {k: sum(v[k] for d, v in days.items() if d >= week_start) for k in ("films", "episodes", "minutes")}

    streak = best = 0
    for i in range((today - start).days + 1):
        streak = streak + 1 if (start + timedelta(days=i)) in days else 0
        best = max(best, streak)

    by_weekday = [0] * 7
    for d, v in days.items():
        by_weekday[d.weekday()] += v["minutes"]
    top_weekday = WEEKDAYS[by_weekday.index(max(by_weekday))] if any(by_weekday) else None

    return {
        "weeks": grid,
        "months": months,
        "totals": totals,
        "hours": round(totals["minutes"] / 60),
        "this_week": this_week,
        "this_week_text": summary(**this_week) if any(this_week.values()) else "Henüz bir şey yok",
        "active_days": len(days),
        "best_streak": best,
        "top_weekday": top_weekday,
        "estimated": estimated,
        "empty": not days,
    }
