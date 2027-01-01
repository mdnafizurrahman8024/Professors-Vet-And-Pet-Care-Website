from django.db import migrations, models


def ask_nobody(apps, schema_editor):
    apps.get_model('core', 'ClinicInfo').objects.update(contact_required=False)


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0013_phone_needed'),
    ]

    operations = [
        migrations.AlterField(
            model_name='clinicinfo',
            name='contact_required',
            field=models.BooleanField(default=False, help_text='Ask everyone for a phone number or email'),
        ),
        migrations.RunPython(ask_nobody, migrations.RunPython.noop),
    ]
