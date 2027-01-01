from django.db import migrations, models


def ask_everyone(apps, schema_editor):
    apps.get_model('core', 'ClinicInfo').objects.update(contact_required=True)


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0014_contact_optional'),
    ]

    operations = [
        migrations.AlterField(
            model_name='clinicinfo',
            name='contact_required',
            field=models.BooleanField(default=True, help_text='Ask everyone for a phone number or email'),
        ),
        migrations.RunPython(ask_everyone, migrations.RunPython.noop),
    ]
