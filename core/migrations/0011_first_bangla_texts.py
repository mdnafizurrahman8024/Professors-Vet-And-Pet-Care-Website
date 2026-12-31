from django.db import migrations

from core.content_bn import MODELS, fill_bangla


def fill(apps, schema_editor):
    from django.apps import apps as real
    fill_bangla(apps.get_model, {(app, name): real.get_model(app, name).BANGLA for app, name in MODELS})


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0010_bangla_photos_reminders'),
        ('shop', '0005_bangla_photos_reminders'),
        ('news', '0002_bangla_photos_reminders'),
        ('gallery', '0004_bangla_photos_reminders'),
    ]

    operations = [migrations.RunPython(fill, migrations.RunPython.noop)]
