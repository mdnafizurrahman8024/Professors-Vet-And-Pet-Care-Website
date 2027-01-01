"""Vaccines by tapping, photos of prescriptions, recovery updates, reminders without an account, and demo data."""
import io
from datetime import timedelta

from django.core import mail
from django.core.files.storage import storages
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from PIL import Image

from accounts.models import CustomUser
from accounts.privacy import delete_account
from appointments import care, reminders
from appointments.models import Appointment, PrescriptionPhoto, RecoveryUpdate, Vaccine
from appointments.services import local_now
from core import demo
from core.models import DemoItem
from inbox.models import Message
from results.numbers import results
from results.research import COLUMNS, rows
from shop.models import Product

DAY = timedelta(days=1)


def photo(name='rx.jpg'):
    data = io.BytesIO()
    Image.new('RGB', (40, 50), 'white').save(data, 'JPEG')
    return SimpleUploadedFile(name, data.getvalue(), 'image/jpeg')


def pdf():
    return SimpleUploadedFile('rx.pdf', b'%PDF-1.4 demo', 'application/pdf')


@override_settings(ADMIN_EMAILS=['admin@example.com'], EMAIL_HOST='smtp.test', EMAIL_IN_BACKGROUND=False)
class RecordsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = CustomUser.objects.create_user(email='admin@example.com', password='x-admin-44', is_staff=True)
        cls.owner = CustomUser.objects.create_user(email='rima@example.com', password='x-rima-44', first_name='Rima', is_verified=True)

    def setUp(self):
        self.today = local_now().date()
        self.client.force_login(self.admin, backend='accounts.backends.EmailOrPhoneBackend')

    def save(self, pk=None, **data):
        fields = {'service_type': 'Vaccination & Deworming', 'date': self.today.isoformat(), 'time': '17:00', 'fee': '500', 'pet_name': 'Mini',
                  'pet_species': 'Cat', 'status': 'COMPLETED', 'payment_status': 'PAID', 'vaccine_list': '1', **data}
        url = f'/admin/visits/{pk}/' if pk else '/admin/visits/new/'
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(url, fields, follow=True)

    def visit(self, **fields):
        return Appointment.objects.create(**{'pet_name': 'Mini', 'pet_species': 'Cat', 'service_type': 'x', 'appointment_date': self.today - 10 * DAY,
                                             'appointment_time': '17:00', 'symptoms': 'x', 'status': 'COMPLETED', **fields})

    def test_vaccines_are_ticked_while_adding_and_changed_later(self):
        due = self.today + 365 * DAY
        page = self.save(breed_type='CROSS', vaccinated='PARTLY', vac=['Rabies', 'Cat flu (FVRCP)'],
                         **{'given:Rabies': self.today.isoformat(), 'next:Rabies': due.isoformat()})
        self.assertContains(page, 'Saved. You can change it at any time.')
        visit = Appointment.objects.get()
        self.assertEqual((visit.breed_type, visit.vaccinated), ('CROSS', 'PARTLY'))
        rabies, flu = visit.vaccines.get(name='Rabies'), visit.vaccines.get(name='Cat flu (FVRCP)')
        self.assertEqual((rabies.given_on, rabies.next_due, rabies.by_clinic), (self.today, due, True))
        self.assertEqual((flu.given_on, flu.next_due), (None, None))
        self.save(visit.pk, vac=['Rabies'], other_vaccine='Nobivac', **{'given:Rabies': self.today.isoformat(), 'next:Rabies': (due + DAY).isoformat()})
        self.assertEqual({v.name: v.next_due for v in visit.vaccines.all()}, {'Rabies': due + DAY, 'Nobivac': None})
        self.assertEqual(visit.vaccines.get(name='Rabies').pk, rabies.pk)
        self.assertContains(self.save(visit.pk, vac=['Rabies'], **{'given:Rabies': self.today.isoformat(), 'next:Rabies': self.today.isoformat()}),
                            'The next date must be after the day it was given.')
        self.assertEqual(visit.vaccines.count(), 2)  # a mistake changes nothing

    def test_lists_differ_for_dog_and_cat(self):
        self.assertIn('DHPPi', care.usual_vaccines('Dog'))
        self.assertNotIn('DHPPi', care.usual_vaccines('Cat'))
        self.assertIn('Cat flu (FVRCP)', care.usual_vaccines('Cat'))
        self.assertIn('Rabies', care.usual_vaccines('Bird'))

    def test_prescription_photos_reach_only_the_owner(self):
        visit = self.visit(user=self.owner)
        page = self.save(visit.pk, prescriptions=[photo(), pdf()])
        self.assertEqual(visit.prescriptions.count(), 2)
        self.assertEqual(Message.objects.filter(user=self.owner, topic='BOOKING').count(), 1)
        self.assertContains(self.save(visit.pk, prescriptions=[SimpleUploadedFile('x.exe', b'MZ')]), 'Please attach a JPG')
        first = visit.prescriptions.first()
        self.assertContains(page, '/visit-file/')
        self.client.logout()
        self.client.force_login(self.owner, backend='accounts.backends.EmailOrPhoneBackend')
        shown = self.client.get('/accounts/dashboard/?tab=appointments')
        self.assertContains(shown, '/visit-file/')
        self.client.logout()
        opened = self.client.get(care.file_url(first))
        self.assertEqual((opened.status_code, opened['Content-Type']), (200, 'image/jpeg'))
        self.assertIn('no-store', opened['Cache-Control'])
        self.assertEqual(self.client.get('/visit-file/guess/').status_code, 404)
        self.assertEqual(self.client.get(f'/admin/visits/{visit.pk}/').status_code, 302)
        name = first.file.name
        self.client.force_login(self.admin, backend='accounts.backends.EmailOrPhoneBackend')
        self.save(visit.pk, remove_prescription=[first.pk])
        self.assertEqual(visit.prescriptions.count(), 1)
        self.assertFalse(storages['private'].exists(name))

    def test_recovery_updates_come_later(self):
        visit = self.visit(user=self.owner)
        url = f'/admin/visits/{visit.pk}/update/'
        self.client.post(url, {'outcome': 'IMPROVING', 'note': 'Eats well', 'day': (self.today - 5 * DAY).isoformat(), 'photo': photo()})
        self.client.post(url, {'outcome': 'RECOVERED', 'day': self.today.isoformat()})
        self.client.post(url, {'outcome': 'SAME', 'day': (self.today - 8 * DAY).isoformat()})  # an older day does not win
        visit.refresh_from_db()
        self.assertEqual((visit.updates.count(), visit.outcome), (3, 'RECOVERED'))
        for bad in ({}, {'note': 'x', 'day': (self.today + DAY).isoformat()}, {'note': 'x', 'day': '2001-01-01'}):
            self.client.post(url, bad)
        self.assertEqual(visit.updates.count(), 3)
        self.client.post(url, {'remove': visit.updates.first().pk})
        visit.refresh_from_db()
        self.assertEqual(visit.outcome, 'IMPROVING')
        self.client.logout()
        self.assertEqual(self.client.post(url, {'note': 'x'}).status_code, 302)
        self.assertEqual(visit.updates.count(), 2)

    def test_the_app_gets_everything(self):
        from rest_framework.authtoken.models import Token
        visit = self.visit(user=self.owner, breed_type='LOCAL')
        care.add_prescriptions(visit, [photo()])
        care.add_update(visit, {'outcome': 'RECOVERED', 'note': 'Fine'}, photo())
        token = Token.objects.create(user=self.owner)
        got = self.client.get('/api/v1/me/appointments/', headers={'Authorization': f'Token {token.key}'}).json()[0]
        self.assertEqual((got['breed_type'], got['updates'][0]['note'], got['prescriptions'][0]['is_pdf']), ('LOCAL', 'Fine', False))
        self.assertEqual(self.client.get(got['prescriptions'][0]['url']).status_code, 200)
        self.assertEqual(self.client.get(got['updates'][0]['photo_url']).status_code, 200)

    def test_reminders_without_an_account(self):
        due = self.today + 3 * DAY
        silent, mailed = self.visit(owner_phone='01712345678', owner_name='Karim'), self.visit(owner_email='salma@example.com')
        for v in (silent, mailed):
            Vaccine.objects.create(visit=v, pet_name='Mini', name='Rabies', next_due=due, by_clinic=True)
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(reminders.send_reminders(self.today), 1)
        self.assertEqual([m.to for m in mail.outbox], [['salma@example.com']])
        row = {r['visit']: r for r in reminders.due_soon()}
        self.assertEqual((row[silent.pk]['way'], row[silent.pk]['told']), ('', False))
        self.assertEqual((row[mailed.pk]['way'], row[mailed.pk]['told']), ('email', True))
        self.assertTrue(row[silent.pk]['whatsapp'].startswith('https://wa.me/8801712345678?text='))
        self.assertContains(self.client.get('/admin/'), 'https://wa.me/8801712345678')
        self.client.post('/admin/told/', {'kind': 'vaccine', 'id': row[silent.pk]['id']})
        self.assertTrue(all(r['told'] for r in reminders.due_soon()))

    def test_older_visits_join_the_account_with_the_same_confirmed_email(self):
        older, other = self.visit(owner_email='RIMA@example.com'), self.visit(owner_email='x@example.com')
        unproven = CustomUser.objects.create_user(email='x@example.com', password='x-x-44')
        from appointments.services import visits_of
        self.assertEqual([v.pk for v in visits_of(self.owner)], [older.pk])
        self.assertEqual(list(visits_of(unproven)), [])
        other.refresh_from_db()
        self.assertIsNone(other.user)
        self.save(owner_email='rima@example.com', pet_name='New')
        self.assertEqual(Appointment.objects.get(pet_name='New').user, self.owner)

    def test_research_and_results_and_deleting(self):
        visit = self.visit(user=self.owner, owner_name='Rima', breed_type='EXOTIC', diagnosis='Fever')
        Vaccine.objects.create(visit=visit, user=self.owner, pet_name='Mini', name='Rabies', by_clinic=True)
        care.add_prescriptions(visit, [photo()])
        care.add_update(visit, {'outcome': 'RECOVERED', 'note': 'Mini of Rima is well, call 01712345678'}, photo())
        row = dict(zip(COLUMNS, next(rows())))
        self.assertEqual((row['breed_type'], row['vaccines'], row['prescription_photos']), ('exotic', 'Rabies', '1'))
        self.assertTrue(row['recovery'].startswith('day 10: recovered'))
        for secret in ('Rima', 'Mini', '01712345678'):
            self.assertNotIn(secret, row['recovery'])
        self.assertEqual(results()['breeds'][0]['count'], 1)
        files = [visit.prescriptions.first().file.name, visit.updates.first().photo.name]
        with self.captureOnCommitCallbacks(execute=True):
            delete_account(self.owner, 'x-rima-44')
        self.assertFalse(PrescriptionPhoto.objects.exists())
        self.assertNotIn('Rima', RecoveryUpdate.objects.get().note)
        self.assertFalse(any(storages['private'].exists(f) for f in files))


@override_settings(ADMIN_EMAILS=['admin@example.com'], EMAIL_HOST='smtp.test', EMAIL_IN_BACKGROUND=False, DAILY_REMINDERS=False)
class DemoTests(TestCase):
    def setUp(self):
        self.admin = CustomUser.objects.create_user(email='admin@example.com', password='x-admin-44', is_staff=True)
        self.client.force_login(self.admin, backend='accounts.backends.EmailOrPhoneBackend')

    def test_it_comes_and_goes_without_touching_anything_real(self):
        mine = Appointment.objects.create(pet_name='Real', service_type='x', appointment_date=local_now().date(), appointment_time='17:00', symptoms='x')
        before = {m: m.objects.count() for m in (Appointment, CustomUser, Product, Vaccine, Message)}
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post('/admin/demo/', {'action': 'add'})
            self.assertGreater(demo.count(), 100)
            self.client.post('/admin/demo/', {'action': 'add'})  # twice changes nothing
            reminders.send_reminders()
        self.assertEqual(mail.outbox, [])
        self.assertFalse(CustomUser.objects.filter(email__endswith='.invalid', is_active=True).exists())
        for path in ('/', '/shop/', '/news/', '/gallery/', '/community/', '/admin/', '/admin/results/', '/accounts/dashboard/?tab=appointments'):
            self.assertContains(self.client.get(path), 'emo')
        shown = PrescriptionPhoto.objects.first()
        self.assertEqual(self.client.get(care.file_url(shown))['Content-Type'], 'image/webp')
        kept = Product.objects.filter(name__contains='(demo)').first()
        kept.name = 'A real collar'
        kept.save()
        self.client.post('/admin/demo/', {'action': 'remove'})
        after = {m: m.objects.count() for m in before}
        self.assertEqual(after, {**before, Product: before[Product] + 1})
        self.assertTrue(storages['default'].exists(kept.image.name))
        self.assertFalse(DemoItem.objects.exists())
        self.assertTrue(Appointment.objects.filter(pk=mine.pk).exists())
        self.assertEqual(len(storages['private'].listdir('demo')[1]), 0)

    def test_only_the_clinic_can(self):
        self.client.logout()
        self.client.post('/admin/demo/', {'action': 'add'})
        self.assertEqual(demo.count(), 0)
