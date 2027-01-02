import json

from django.db import migrations

OLD, NEW = '1316254500', '1338848565'


def new_number(apps, schema_editor):
    """The clinic has a new number: on the page, in the emergency notice, and for bKash and Nagad. Past orders keep what was written then."""
    for app, name, fields in (('core', 'ClinicInfo', ('cell_number', 'emergency_contact')), ('core', 'NoticeOffer', ('content', 'bangla')),
                              ('shop', 'PaymentMethod', ('account_number',))):
        for item in apps.get_model(app, name).objects.all():
            changed = []
            for field in fields:
                value = getattr(item, field)
                text = json.dumps(value, ensure_ascii=False) if isinstance(value, (dict, list)) else str(value or '')
                if OLD in text:
                    text = text.replace(OLD, NEW)
                    setattr(item, field, json.loads(text) if isinstance(value, (dict, list)) else text)
                    changed.append(field)
            if changed:
                item.save(update_fields=changed)


class Migration(migrations.Migration):
    dependencies = [('core', '0015_contact_needed'), ('shop', '0005_bangla_photos_reminders')]
    operations = [migrations.RunPython(new_number, migrations.RunPython.noop)]
