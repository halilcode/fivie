"""Bir yapımın ilk kaydı "tekrar izleme" olamaz: daha önce izlemeden tekrar izlendi diye girilmiş kayıtları ilk izlemeye çevirir."""
from django.db import migrations
from django.db.models import Min


def fix(apps, schema_editor):
    Review = apps.get_model("core", "Review")
    firsts = Review.objects.values("user_id", "title_id").annotate(first=Min("pk")).values_list("first", flat=True)
    Review.objects.filter(pk__in=list(firsts), rewatch=True).update(rewatch=False)


class Migration(migrations.Migration):
    dependencies = [("core", "0008_review_text_limit")]
    operations = [migrations.RunPython(fix, migrations.RunPython.noop)]
