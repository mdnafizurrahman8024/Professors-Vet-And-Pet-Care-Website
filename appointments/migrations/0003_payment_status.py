from django.db import migrations


def forwards(apps, schema_editor):
    apps.get_model('appointments', 'Appointment').objects.filter(is_paid=True).update(payment_status='PAID')


class Migration(migrations.Migration):
    dependencies = [('appointments', '0002_offers_payments_news')]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
