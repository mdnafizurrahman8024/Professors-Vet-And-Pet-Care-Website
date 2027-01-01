"""
Sample content to show the site with something in every section, and its removal.
Every record says "demo" in its name, and DemoItem remembers it. remove() deletes exactly those records and pictures.
Nothing is emailed: records are written directly, and the demo owners cannot log in.
"""
import random
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, time, timedelta
from decimal import Decimal
from pathlib import Path

from django.apps import apps
from django.conf import settings
from django.core.files.base import ContentFile
from django.core.files.storage import storages
from django.db import transaction
from django.utils import timezone

from accounts.models import CustomUser, Pet
from appointments.models import Appointment, PrescriptionPhoto, RecoveryUpdate, Service, Vaccine
from community.models import Review
from gallery.models import SurgeryCase, SurgeryCategory
from inbox.models import Message
from news.models import NewsPost
from shop.models import Category, Order, OrderItem, PaymentEvent, Product
from shop.pricing import PricingError

from .models import DemoItem, NoticeOffer

PICTURES = Path(__file__).resolve().parent / 'demo_photos'
PRIVATE = ('prescription', 'leg-before', 'leg-after', 'cat-after')  # photos of a visit are never public
# Which text shows that a record is still a demo. Someone may have turned one into a real product.
NAMES = {'shop.product': 'name', 'core.noticeoffer': 'title', 'news.newspost': 'title', 'gallery.surgerycase': 'title',
         'appointments.appointment': 'owner_name', 'shop.order': 'full_name', 'accounts.pet': 'name', 'accounts.customuser': 'first_name',
         'inbox.message': 'text', 'shop.category': 'name', 'gallery.surgerycategory': 'name'}
# Deleted in this order, so nothing that is still used stands in the way.
ORDER = ['inbox.message', 'core.noticeoffer', 'news.newspost', 'gallery.surgerycase', 'gallery.surgerycategory', 'shop.order',
         'appointments.appointment', 'accounts.pet', 'shop.product', 'shop.category', 'accounts.customuser']

PRODUCTS = [
    # picture, category, animal, price, stock, English, Bangla, short text in both
    ('dog-food', 'pet-food', 'DOG', 1850, 24, 'Dog food, chicken and rice, 3 kg', 'কুকুরের খাবার, মুরগি ও ভাত, ৩ কেজি', 'Daily food for grown dogs', 'বড় কুকুরের প্রতিদিনের খাবার'),
    ('cat-food', 'pet-food', 'CAT', 1650, 2, 'Cat food, tuna, 3 kg', 'বিড়ালের খাবার, টুনা, ৩ কেজি', 'Daily food for grown cats', 'বড় বিড়ালের প্রতিদিনের খাবার'),
    ('toys', 'toys', 'DOG', 280, 40, 'Ball and rope toy', 'বল ও দড়ির খেলনা', 'For playing and clean teeth', 'খেলার জন্য, দাঁতও পরিষ্কার থাকে'),
    ('leash', 'accessories', 'ALL', 450, 18, 'Collar with leash', 'কলার ও দড়ি', 'Strong, with a soft inside', 'মজবুত, ভেতরটা নরম'),
    ('feeder', 'gadgets', 'ALL', 4200, 5, 'Feeder with a timer', 'টাইমার দেওয়া খাবারের যন্ত্র', 'Gives food at the time you set', 'ঠিক করা সময়ে নিজে খাবার দেয়'),
    ('shampoo', 'grooming', 'ALL', 380, 0, 'Neem shampoo, 250 ml', 'নিম শ্যাম্পু, ২৫০ মিলি', 'Gentle on the skin', 'ত্বকের জন্য কোমল'),
    ('dewormer', 'veterinary-medicine', 'ALL', 220, 60, 'Deworming tablets', 'কৃমির ট্যাবলেট', 'Ask the doctor for the right dose', 'কতটুকু দেবেন ডাক্তারকে জিজ্ঞেস করুন'),
]
# animal, breed, type, disease, problem, medicines, advice, surgery, service
CASES = [
    ('Dog', 'Local', 'LOCAL', 'Skin infection', 'Scratching and losing hair for a week', 'Ointment, 2 times a day for 10 days', 'Keep the bed clean and dry.', False, 'Skin & Dermatology Care'),
    ('Cat', 'Persian', 'EXOTIC', 'Cat flu', 'Sneezing, watery eyes, eats little', 'Eye drops, 3 times a day for 5 days', 'Keep it warm and give soft food.', False, 'General Health Checkup'),
    ('Dog', 'German Shepherd', 'EXOTIC', 'Tick fever', 'Fever and weak since two days', 'Tablet, morning and night for 14 days', 'Check the coat for ticks every day.', False, 'General Health Checkup'),
    ('Cat', 'Local', 'LOCAL', 'Ringworm', 'Round patches without hair', 'Cream, once a day for 3 weeks', 'Wash your hands after touching it.', False, 'Skin & Dermatology Care'),
    ('Dog', 'Spitz cross', 'CROSS', 'Parvovirus', 'Vomiting and loose stool', 'Saline and injections at the clinic', 'Keep it away from other dogs.', False, 'Emergency & Trauma Care'),
    ('Dog', 'Local', 'LOCAL', 'Fracture', 'Hit by a vehicle, cannot stand on one leg', 'Pain medicine for 5 days', 'Rest for six weeks.', True, 'Fracture and bone surgery'),
    ('Cat', 'Persian cross', 'CROSS', 'Healthy, neutered', 'Came for neutering', 'Pain medicine for 3 days', 'Keep the cone on for 10 days.', True, 'Spay or neuter surgery'),
    ('Rabbit', 'New Zealand White', 'EXOTIC', 'Ear mites', 'Shaking its head, scabs in the ear', 'Ear drops for 7 days', 'Clean the cage every day.', False, 'General Health Checkup'),
    ('Bird', 'Budgerigar', 'EXOTIC', 'Cold', 'Sits still with puffed feathers', 'Drops in the water for 5 days', 'Keep it out of the wind.', False, 'General Health Checkup'),
]


class DemoError(PricingError):
    """Shown to the clinic as it is."""


def count():
    return DemoItem.objects.exclude(model='file').count()


def _upload():
    """Every picture once. Records share them, because all of them go together."""
    def put(job):
        alias, name = job
        return job, storages[alias].save(f'demo/{name}.webp', ContentFile((PICTURES / f'{name}.webp').read_bytes()))

    jobs = [('default', p.stem) for p in PICTURES.glob('*.webp') if p.stem != 'prescription'] + [('private', n) for n in PRIVATE]
    with ThreadPoolExecutor(max_workers=6) as pool:
        return dict(pool.map(put, jobs))


def _drop(files):
    def drop(job):
        try:
            storages[job[0]].delete(job[1])
        except Exception:  # a picture that is already gone must not stop the rest
            pass

    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(drop, files))


def add():
    if DemoItem.objects.exists():
        raise DemoError('The demo data is already there.')
    files = _upload()
    try:
        with transaction.atomic():
            made = _make({name: path for (alias, name), path in files.items() if alias == 'default'},
                         {name: path for (alias, name), path in files.items() if alias == 'private'})
            DemoItem.objects.bulk_create(
                [DemoItem(model=x._meta.label_lower, item=x.pk) for x in made]
                + [DemoItem(model='file', item=n, file=f'{alias}:{path}') for n, ((alias, _), path) in enumerate(files.items())])
    except BaseException:
        _drop([(alias, path) for (alias, _), path in files.items()])
        raise
    return len(made)


def _category(model, slug, made):
    found = model.objects.filter(slug=slug).first() or model.objects.first()
    if not found:
        found = model.objects.create(name='Demo', slug='demo')
        made.append(found)
    return found


def _make(public, private):
    now, today, pick = timezone.now(), timezone.localdate(), random.Random(7)
    made = []

    def at(day, hour=17):
        return timezone.make_aware(datetime.combine(day, time(hour, pick.randrange(0, 60, 5))))

    # People. They have no password and are switched off, so nobody can log in as one of them.
    owners = []
    for n, (last, photo) in enumerate((('Rahim', None), ('Salma', None), ('Karim', None)), 1):
        owner = CustomUser(username=f'demo-{n}', email=f'demo-{n}@example.invalid', first_name='Demo', last_name=last, is_active=False, reminders_on=False)
        owner.set_unusable_password()
        owners.append(owner)
    for owner in owners:
        owner.save()
    made += owners
    pets = [Pet(owner=owners[0], name='Tommy (demo)', species='Dog', breed='Local', breed_type='LOCAL', gender='Male', age_years=3, photo=public['pet-dog']),
            Pet(owner=owners[1], name='Mini (demo)', species='Cat', breed='Persian cross', breed_type='CROSS', gender='Female', age_years=2, photo=public['pet-cat'])]
    admin = CustomUser.objects.filter(email__iexact=settings.ADMIN_EMAILS[0]).first() if settings.ADMIN_EMAILS else None
    if admin:  # so "My pets" and "My visits" of the clinic's own log-in have something to show too
        pets.append(Pet(owner=admin, name='Tommy (demo)', species='Dog', breed='Local', breed_type='LOCAL', gender='Male', age_years=3, photo=public['pet-dog']))
    Pet.objects.bulk_create(pets)
    made += pets

    # Shop
    products = []
    for picture, slug, animal, price, stock, name, bn, short, short_bn in PRODUCTS:
        products.append(Product.objects.create(
            name=f'{name} (demo)', slug=f'demo-{picture}', sku=f'DEMO-{picture.upper()}', category=_category(Category, slug, made), target_pet=animal,
            short_description=short, description=f'{short}. This is a demo item to show how the shop looks.', price=price, stock_quantity=stock,
            image=public[picture], manufacturer='Demo', is_featured=picture in ('dog-food', 'cat-food', 'feeder', 'toys'),
            bangla={'name': f'{bn} (ডেমো)', 'short_description': short_bn, 'description': f'{short_bn}। দোকান কেমন দেখায় তা বোঝাতে এটি একটি ডেমো পণ্য।', 'manufacturer': 'ডেমো'}))
    made += products
    offer = NoticeOffer.objects.create(
        title='15% off dog food (demo)', content='A demo offer. The price falls by itself between the first and the last day.', badge_text='Offer',
        badge_type='OFFER', is_marquee=False, discount_percentage=15, image=public['offer-food'], priority=20,
        start_date=now - timedelta(days=2), end_date=now + timedelta(days=20), link_url=f'/shop/product/{products[0].slug}/',
        bangla={'title': 'কুকুরের খাবারে ১৫% ছাড় (ডেমো)', 'content': 'এটি একটি ডেমো অফার। শুরু ও শেষ দিনের মধ্যে দাম নিজে থেকেই কমে।', 'badge_text': 'অফার'})
    offer.products.add(products[0])
    camp = NoticeOffer.objects.create(
        title='Free vaccine advice on Friday (demo)', content='A demo notice, to show how a health camp is announced.', badge_text='Camp', badge_type='CAMP',
        is_marquee=False, image=public['vaccine-day'], priority=19, start_date=now - timedelta(days=1), end_date=now + timedelta(days=30), link_url='/appointments/book/',
        bangla={'title': 'শুক্রবার বিনামূল্যে টিকার পরামর্শ (ডেমো)', 'content': 'ক্যাম্পের খবর কেমন দেখায় তা বোঝাতে এটি একটি ডেমো নোটিশ।', 'badge_text': 'ক্যাম্প'})
    news = [NewsPost.objects.create(title=f'{title} (demo)', kind=kind, summary=text, body=f'{text}\n\nThis is a demo post.', image=public[picture],
                                    published_at=now - timedelta(days=days), bangla={'title': f'{bn} (ডেমো)', 'summary': text_bn, 'body': f'{text_bn}\n\nএটি একটি ডেমো লেখা।'})
            for title, bn, kind, picture, days, text, text_bn in (
                ('Water for pets on hot days', 'গরমের দিনে প্রাণীর পানি', 'TIP', 'summer-water', 2, 'Put clean water in the shade and change it twice a day.', 'ছায়ায় পরিষ্কার পানি রাখুন, দিনে দুইবার বদলান।'),
                ('When the next vaccine is due', 'পরের টিকা কবে', 'TIP', 'vaccine-day', 6, 'The app reminds you a week before the day.', 'তারিখের এক সপ্তাহ আগে অ্যাপ মনে করিয়ে দেয়।'),
                ('New waiting room for cats', 'বিড়ালের জন্য আলাদা বসার জায়গা', 'UPDATE', 'clinic-care', 12, 'Cats now wait away from dogs, so they stay calm.', 'বিড়াল এখন কুকুর থেকে দূরে বসে, তাই শান্ত থাকে।'))]
    gallery = [SurgeryCase.objects.create(
        title=f'{title} (demo)', category=_category(SurgeryCategory, slug, made), pet_name=pet, pet_species=animal, pet_breed='Local', case_summary=was,
        procedure_details=done, recovery_outcome=then, outcome='Recovered', primary_image=public[main], before_image=public[before] if before else None,
        after_image=public[after] if after else None, treatment_date=today - timedelta(days=days), is_featured=True,
        bangla={'title': f'{bn} (ডেমো)', 'pet_breed': 'দেশি', 'case_summary': was_bn, 'procedure_details': done_bn, 'recovery_outcome': then_bn, 'outcome': 'সুস্থ'})
        for title, bn, slug, pet, animal, main, before, after, days, was, was_bn, done, done_bn, then, then_bn in (
            ('Wound on the front leg', 'সামনের পায়ের ক্ষত', 'soft-tissue', 'Tommy', 'Dog', 'leg-after', 'leg-before', 'leg-after', 20, 'A deep cut from a wire.', 'তারে লেগে গভীর কাটা।',
             'The wound was cleaned and stitched.', 'ক্ষত পরিষ্কার করে সেলাই দেওয়া হয়েছে।', 'Walks normally after two weeks.', 'দুই সপ্তাহ পর স্বাভাবিক হাঁটছে।'),
            ('Spaying a cat', 'বিড়ালের বন্ধ্যাকরণ', 'general-clinical', 'Mini', 'Cat', 'cat-after', 'cat-before', 'cat-after', 34, 'Came for a planned operation.', 'আগে থেকে ঠিক করা অপারেশন।',
             'Done under full sleep in 40 minutes.', 'সম্পূর্ণ অজ্ঞান করে ৪০ মিনিটে করা হয়েছে।', 'The stitches came out on day 10.', '১০ দিনে সেলাই কাটা হয়েছে।'),
            ('Cleaning of the teeth', 'দাঁত পরিষ্কার', 'dental', 'Rocky', 'Dog', 'teeth', None, None, 48, 'Bad smell and hard food was left.', 'মুখে গন্ধ, শক্ত খাবার খেত না।',
             'The teeth were cleaned with ultrasound.', 'আলট্রাসাউন্ড দিয়ে দাঁত পরিষ্কার করা হয়েছে।', 'Eats well again.', 'আবার ভালো খাচ্ছে।'))]
    made += [offer, camp, *news, *gallery]

    # Patients of the last twelve months, for the charts and the patient list
    services = {kind: list(Service.objects.filter(kind=kind).values_list('name', flat=True)) or ['Visit'] for kind in ('VISIT', 'SURGERY')}
    visits, names = [], ['Tommy', 'Mini', 'Rocky', 'Bagha', 'Pushi', 'Lalu', 'Snow', 'Tiger', 'Moti', 'Jerry']

    def visit(day, case, **more):
        animal, breed, breed_type, disease, problem, medicines, advice, surgery, service = case
        kind = 'SURGERY' if surgery else 'VISIT'
        fields = {
            'booking_id': f'DEMO-{len(visits) + 1:03d}', 'owner_name': f'Demo owner {len(visits) % 9 + 1}', 'owner_phone': f'010000000{len(visits) % 90 + 10}',
            'owner_address': 'Rajshahi', 'pet_name': names[len(visits) % len(names)], 'pet_species': animal, 'pet_breed': breed, 'breed_type': breed_type,
            'pet_age': f'{pick.randint(1, 9)} years', 'pet_gender': pick.choice(['Male', 'Female']), 'kind': kind, 'service_type': service if service in services[kind] else services[kind][0],
            'duration_minutes': 60 if surgery else 20, 'appointment_date': day, 'appointment_time': time(pick.randint(16, 20), pick.choice([0, 20, 40])),
            'symptoms': problem, 'diagnosis': disease, 'prescribed_medicines': medicines, 'doctor_advice': advice, 'status': 'COMPLETED',
            'consultation_fee': Decimal(pick.choice([3500, 5000, 7000]) if surgery else 500), 'payment_method': pick.choice(['COD', 'BKASH']),
            'payment_status': 'PAID', 'is_paid': True, 'weight_kg': Decimal(pick.randint(20, 280)) / 10, 'temperature_c': Decimal(pick.randint(380, 401)) / 10,
            'vaccinated': pick.choice(['YES', 'PARTLY', 'NO']), 'outcome': pick.choice(['RECOVERED', 'RECOVERED', 'RECOVERED', 'IMPROVING', 'SAME']),
            'source': pick.choice(['WEB', 'APP', 'CLINIC', 'CLINIC'])}
        visits.append(Appointment(**{**fields, **more}))
        return visits[-1]

    for back in range(12):
        start = (today.replace(day=1) - timedelta(days=30 * back)).replace(day=1)
        last = min(today, (start + timedelta(days=32)).replace(day=1) - timedelta(days=1))
        for _ in range(pick.randint(3, 6)):
            visit(start + timedelta(days=pick.randint(0, (last - start).days)), pick.choice(CASES))
    wound = ('Dog', 'Local', 'LOCAL', 'Wound', 'A deep cut on the front leg', 'Tab. Cefalexin 250 mg, 1+0+1, 7 days\nSyr. Meloxicam, 0+0+1, 3 days', 'Rest. Keep the leg dry.', False, 'Emergency & Trauma Care')
    healthy = ('Cat', 'Persian cross', 'CROSS', 'Healthy', 'Came for vaccines', '', 'All is well. Come again for the next vaccine.', False, 'Vaccination & Deworming')
    shown = []
    for owner, pet in [(owners[0], pets[0]), *([(admin, pets[2])] if admin else [])]:
        shown.append(visit(today - timedelta(days=20), wound, user=owner, pet=pet, pet_name=pet.name, outcome='RECOVERED', vaccinated='PARTLY', source='APP'))
    shots = visit(today - timedelta(days=360), healthy, user=owners[1], pet=pets[1], pet_name=pets[1].name, vaccinated='YES', outcome='RECOVERED')
    alone = visit(today - timedelta(days=360), healthy, pet_name='Pushi', vaccinated='PARTLY', source='CLINIC')  # no account, no email: the clinic calls
    # After closing time, so they never take a time from a real customer.
    later = {'payment_status': 'UNPAID', 'is_paid': False, 'diagnosis': '', 'prescribed_medicines': '', 'doctor_advice': '', 'outcome': ''}
    visit(today, CASES[1], status='CONFIRMED', appointment_time=time(22, 0), **later)
    visit(today + timedelta(days=1), CASES[0], status='PENDING', appointment_time=time(22, 0), **later)
    visit(today + timedelta(days=2), CASES[5], status='PENDING', appointment_time=time(22, 0), **later)
    Appointment.objects.bulk_create(visits)
    made += visits

    def vaccine(v, name, due_in):
        due = today + timedelta(days=due_in)
        return Vaccine(user=v.user, pet=v.pet, visit=v, pet_name=v.pet_name, name=name, given_on=v.appointment_date, next_due=due, by_clinic=True, reminded_for=due if v.user_id else None)

    Vaccine.objects.bulk_create([*(vaccine(v, 'Rabies', 345) for v in shown), *(vaccine(v, 'DHPPi', 5) for v in shown), vaccine(shots, 'Rabies', 5),
                                 vaccine(shots, 'Cat flu (FVRCP)', 5), vaccine(alone, 'Rabies', 4)])
    PrescriptionPhoto.objects.bulk_create([PrescriptionPhoto(visit=v, file=private['prescription']) for v in shown])
    RecoveryUpdate.objects.bulk_create([RecoveryUpdate(visit=v, day=v.appointment_date + timedelta(days=days), outcome=outcome, note=note, photo=private[photo])
                                        for v in shown for days, outcome, note, photo in (
                                            (0, '', 'Before the treatment.', 'leg-before'), (3, 'IMPROVING', 'The swelling is less and it eats well.', 'leg-after'),
                                            (14, 'RECOVERED', 'The stitches are out. It walks normally.', 'leg-after'))])

    # Sales of the last twelve months
    orders, lines = [], []
    for n in range(30):
        day = today - timedelta(days=(n * 12) if n > 2 else n)
        bought = [(product, pick.randint(1, 2)) for product in pick.sample(products, pick.randint(1, 3))]
        subtotal = sum(Decimal(p.price) * q for p, q in bought)
        clinic = n % 3 == 0
        status, paid = ('PENDING', 'SUBMITTED') if n == 1 else ('SHIPPED', 'PAID') if n == 2 else ('DELIVERED', 'PAID')
        orders.append(Order(
            order_number=f'DEMO-{n + 1:03d}', user=admin if n in (2, 5) else owners[n % 3] if not clinic else None, full_name=f'Demo customer {n % 9 + 1}', email='demo-1@example.invalid',
            phone=f'010000000{n + 10}', shipping_address='Demo address, Rajshahi', subtotal=subtotal, delivery_fee=0 if clinic else 60,
            total_amount=subtotal + (0 if clinic else 60), payment_method='COD' if clinic else 'BKASH', payment_status=paid, status=status,
            transaction_id='' if clinic else f'DEMOTRX{n:03d}', source='CLINIC' if clinic else 'WEB'))
        orders[-1].when = at(day, 12)
        lines.append(bought)
    Order.objects.bulk_create(orders)
    OrderItem.objects.bulk_create([OrderItem(order=o, product=p, product_name=p.name, price=p.price, quantity=q, total_price=Decimal(p.price) * q)
                                   for o, bought in zip(orders, lines) for p, q in bought])
    events = [PaymentEvent(order=o, status='PAID', amount=o.total_amount, method=o.payment_method, transaction_id=o.transaction_id) for o in orders if o.payment_status == 'PAID']
    events += [PaymentEvent(visit=v, status='PAID', amount=v.consultation_fee, method=v.payment_method) for v in visits if v.payment_status == 'PAID']
    PaymentEvent.objects.bulk_create(events)
    # The database stamps "now" on new rows, so the real day is written afterwards.
    for o in orders:
        o.created_at = min(o.when, now)
    for e in events:
        e.created_at = e.order.created_at if e.order_id else min(at(e.visit.appointment_date, 20), now)
    Order.objects.bulk_update(orders, ['created_at'])
    PaymentEvent.objects.bulk_update(events, ['created_at'])
    made += orders

    Review.objects.bulk_create([Review(user=owner, pet_name=pet, pet_species=animal, photo=public[photo], problem=problem, story=story, helped=a, treatment=b, service=c, status=status, reply=reply)
                                for owner, pet, animal, photo, problem, story, a, b, c, status, reply in (
                                    (owners[0], 'Tommy', 'Dog', 'leg-after', 'Cut on the leg', 'A demo review: the wound was treated the same evening.', 5, 5, 4, 'APPROVED', 'Thank you. (demo)'),
                                    (owners[1], 'Mini', 'Cat', 'pet-cat', 'Vaccines', 'A demo review: the reminder came a week before.', 5, 4, 5, 'APPROVED', ''),
                                    (owners[2], 'Rocky', 'Dog', 'teeth', 'Bad smell from the mouth', 'A demo review that waits for the clinic to approve it.', 4, 5, 4, 'PENDING', ''))])
    Message.objects.bulk_create([
        Message(user=owners[0], sender=owners[0], to_clinic=True, text='Tommy is eating well now. When should I come again? (demo)', read_at=now),
        Message(user=owners[0], sender=admin, to_clinic=False, text='Good to hear. Please come after seven days. (demo)', read_at=now),
        Message(user=owners[1], sender=owners[1], to_clinic=True, text='Can Mini get two vaccines on the same day? (demo)')])
    if admin:
        note = Message.objects.create(user=admin, automatic=True, topic='BOOKING', visit=shown[-1], text="The doctor's prescription for Tommy (demo) is in your visits.",
                                      text_bn='Tommy (ডেমো)-এর প্রেসক্রিপশন আপনার ভিজিটের তালিকায় দেওয়া হয়েছে।')
        made.append(note)
    return made


def _files_of(obj):
    """Pictures of a record and of everything that is deleted with it."""
    found = [getattr(obj, f.name) for f in obj._meta.concrete_fields if hasattr(f, 'upload_to')]
    if isinstance(obj, Appointment):
        found += [p.file for p in obj.prescriptions.all()] + [u.photo for u in obj.updates.all()]
    elif isinstance(obj, CustomUser):
        found += [p.photo for p in obj.pets.all()] + [r.photo for r in obj.reviews.all()] + [m.photo for m in obj.inbox.all()]
    return {('private' if f.storage is storages['private'] else 'default', f.name) for f in found if f}


def remove():
    """Returns (removed, kept). A record whose name no longer says "demo" was made real by someone, so it stays."""
    marks, kept, removed, files, in_use = {}, 0, 0, set(), set()
    for mark in DemoItem.objects.all():
        if mark.model == 'file':
            files.add(tuple(mark.file.split(':', 1)))
        else:
            marks.setdefault(mark.model, []).append(mark.item)
    with transaction.atomic():
        for label in ORDER:
            model = apps.get_model(label)
            found = model.objects.filter(pk__in=marks.get(label, []))
            if model is Appointment:
                found = found.prefetch_related('prescriptions', 'updates')
            elif model is CustomUser:
                found = found.prefetch_related('pets', 'reviews', 'inbox')
            gone = []
            for obj in found:
                # A category that real items use now cannot go either.
                busy = label in ('shop.category', 'gallery.surgerycategory') and (obj.products if label == 'shop.category' else obj.cases).exists()
                if busy or 'demo' not in (getattr(obj, NAMES[label]) or '').lower():
                    kept += 1
                    in_use |= _files_of(obj)
                else:
                    gone.append(obj.pk)
                    files |= _files_of(obj)
            model.objects.filter(pk__in=gone).delete()
            removed += len(gone)
        DemoItem.objects.all().delete()
    _drop(files - in_use)
    return removed, kept
