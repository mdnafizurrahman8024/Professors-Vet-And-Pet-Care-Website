from datetime import time

from django.db import migrations

VISITS = [
    ('General Health Checkup', 'সাধারণ স্বাস্থ্য পরীক্ষা'),
    ('Vaccination & Deworming', 'টিকা ও কৃমিনাশক'),
    ('Minor/Major Surgery Consultation', 'সার্জারি পরামর্শ'),
    ('Orthopedic & Bone Treatment', 'অর্থোপেডিক ও হাড় চিকিৎসা'),
    ('Dental & Oral Hygiene', 'দাঁতের চিকিৎসা'),
    ('Emergency & Trauma Care', 'জরুরী ট্রমা কেয়ার'),
    ('Skin & Dermatology Care', 'চর্মরোগ ও অ্যালার্জি'),
    ('Ultrasound & Diagnostic Followup', 'ডায়াগনস্টিক রিপোর্ট মূল্যায়ন'),
]
SURGERIES = [
    ('Spay or neuter surgery', 'বন্ধ্যাকরণ সার্জারি', 90),
    ('Fracture and bone surgery', 'হাড় ভাঙার সার্জারি', 180),
    ('Tumour or lump removal', 'টিউমার অপসারণ', 120),
    ('Wound and soft tissue surgery', 'ক্ষত ও নরম টিস্যু সার্জারি', 90),
    ('Dental and mouth surgery', 'দাঁত ও মুখের সার্জারি', 90),
    ('Other surgery', 'অন্যান্য সার্জারি', 120),
]


def forwards(apps, schema_editor):
    Service = apps.get_model('appointments', 'Service')
    for order, (name, bangla) in enumerate(VISITS):
        Service.objects.get_or_create(name=name, defaults={'name_bn': bangla, 'sort_order': order})
    for order, (name, bangla, minutes) in enumerate(SURGERIES):
        Service.objects.get_or_create(name=name, defaults={
            'name_bn': bangla, 'kind': 'SURGERY', 'minutes': minutes, 'sort_order': order})
    # Starting hours only. Staff change them in the admin panel. Friday (4) starts as no surgery.
    Schedule = apps.get_model('appointments', 'DoctorSchedule')
    for day in range(7):
        Schedule.objects.get_or_create(kind='SURGERY', day_of_week=day, defaults={
            'start_time': time(10), 'end_time': time(16), 'slot_duration_minutes': 60, 'is_available': day != 4})


class Migration(migrations.Migration):
    dependencies = [('appointments', '0004_services_and_surgery')]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
