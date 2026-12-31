from django.db import migrations


def forwards(apps, schema_editor):
    PaymentMethod = apps.get_model('shop', 'PaymentMethod')
    ClinicInfo = apps.get_model('core', 'ClinicInfo')
    Category = apps.get_model('shop', 'Category')
    NoticeOffer = apps.get_model('core', 'NoticeOffer')
    clinic = ClinicInfo.objects.order_by('id').first()
    # The checkout page used the clinic phone for bKash and Nagad, so keep that number.
    number = clinic.cell_number if clinic else '+8801316254500'
    rows = [
        ('COD', 'Cash on delivery', '', '', 'Pay in cash when you receive it, or at the chamber.', True, 1),
        ('BKASH', 'bKash', number, 'Personal', 'Send Money to this number, then enter the TrxID.', True, 2),
        ('NAGAD', 'Nagad', number, 'Personal', 'Send Money to this number, then enter the TrxID.', True, 3),
        ('ROCKET', 'Rocket', '', '', 'Send Money to this number, then enter the TxnID.', False, 4),
        ('BANK', 'Bank transfer', '', '', 'Transfer to this account, then enter the reference.', False, 5),
    ]
    for code, name, account, kind, text, active, order in rows:
        PaymentMethod.objects.get_or_create(code=code, defaults={
            'name': name, 'account_number': account, 'account_type': kind,
            'instructions': text, 'is_active': active, 'sort_order': order})
    # The food coupon was written for pet food only.
    food = Category.objects.filter(slug='pet-food').first()
    if food:
        NoticeOffer.objects.filter(discount_code='PETFOOD15', category=None).update(category=food)
        for name, slug in (('Gadgets', 'gadgets'), ('Grooming & Hygiene', 'grooming')):
            Category.objects.get_or_create(slug=slug, defaults={'name': name})


class Migration(migrations.Migration):
    dependencies = [
        ('shop', '0002_offers_payments_news'),
        ('core', '0007_offers_payments_news'),
    ]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
