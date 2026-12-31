"""Bangla mode, photos in messages, vaccines, reminders, prescriptions, privacy and phone notifications."""
import base64
import csv
import io
import json
from datetime import timedelta
from unittest.mock import patch

from django.core import mail
from django.test import SimpleTestCase, override_settings
from django.utils import translation
from rest_framework.authtoken.models import Token

from accounts.models import CustomUser, Pet
from appointments import reminders
from appointments.models import Appointment, Service, Vaccine
from appointments.prescription import prescription_url
from appointments.services import local_now
from core import bangla
from core.models import ClinicInfo, NoticeOffer
from inbox import push, web_push
from inbox.models import Browser, Device, Message
from shop.models import Category, Order, Product

from .tests import Base, photo
from .tests_inbox import RequestBase, with_email

DAY = timedelta(days=1)


class BanglaTextTests(SimpleTestCase):
    def test_digits_times_and_what_stays(self):
        for text, shown in {
            '12 left': '১২ left', '৳1,250': '৳১,২৫০', '04:00 PM': 'বিকাল ৪:০০', '12:30 AM': 'রাত ১২:৩০', '12:30 PM': 'দুপুর ১২:৩০',
            '+8801316254500': '+8801316254500', '01316254500,': '01316254500,', 'APT-2701-84A85': 'APT-2701-84A85',
        }.items():
            with self.subTest(text):
                self.assertEqual(bangla.numbers(text), shown)

    def test_people_and_code_are_left_alone(self):
        page = '<p translate="no">Save 5</p><p>Hello 5</p><script>var a = "Save 5"</script><textarea>5</textarea>'
        with patch.object(bangla, '_names', return_value={}):
            self.assertEqual(bangla.translate_page(page), page.replace('Hello 5', 'Hello ৫'))
            self.assertEqual(bangla.translate_page('<button title="Save">Save</button>'), '<button title="সেভ করুন">সেভ করুন</button>')


class BanglaTests(RequestBase):
    def test_a_page_is_bangla_down_to_the_staff_text(self):
        NoticeOffer.objects.create(title='Eid offer', content='x', discount_percentage=10, bangla={'title': 'ঈদ অফার'})
        page = self.client.get('/news/?lang=bn').content.decode()
        self.assertIn('ঈদ অফার', page)
        self.assertNotIn('Eid offer', page)
        self.assertIn('Eid offer', self.client.get('/news/?lang=en').content.decode())

    def test_the_panel_is_bangla_and_has_a_box_for_it(self):
        self.client.force_login(self.staff)
        page = self.client.get('/admin/offers/new/?lang=bn').content.decode()
        for text in ('অফার যোগ করুন', 'শিরোনাম (বাংলায়)', 'সেভ করুন', 'lang="bn"'):
            self.assertIn(text, page)
        self.client.post('/admin/categories/new/', {'name': 'Beds', 'bn_name': 'বিছানা'})
        self.assertEqual(Category.objects.get(name='Beds').bangla, {'name': 'বিছানা'})

    def test_the_app_can_write_one_bangla_text_without_losing_another(self):
        self.sign_in(self.staff)
        self.api.patch('/api/v1/staff/clinic/', {'bangla': {'tagline': 'ক', 'doctor_name': 'খ', 'cell_number': 'x'}}, format='json')
        kept = self.api.patch('/api/v1/staff/clinic/', {'bangla': {'tagline': ''}}, format='json').data['bangla']
        self.assertEqual((kept['doctor_name'], 'tagline' in kept, 'cell_number' in kept), ('খ', False, False))

    def test_errors_reach_the_app_in_its_language(self):
        wrong = {'credential': 'nobody', 'password': 'x'}
        self.api.credentials()
        self.assertIn('পাসওয়ার্ড ভুল', self.api.post('/api/v1/auth/login/', wrong, HTTP_ACCEPT_LANGUAGE='bn').json()['message'])
        self.assertIn('Wrong', self.api.post('/api/v1/auth/login/', wrong).json()['message'])

    def test_search_finds_the_bangla_name(self):
        Product.objects.create(name='Leash', category=Category.objects.create(name='Walk'), price=100, stock_quantity=1,
                               description='x', bangla={'name': 'কুকুরের বেল্ট'})
        self.assertContains(self.client.get('/shop/?q=বেল্ট'), 'Leash')


class PhotoTests(RequestBase):
    def test_a_photo_is_seen_by_the_two_sides_only(self):
        made = self.api.post('/api/v1/inbox/', {'photo': photo()})
        self.assertEqual((made.status_code, made.data['has_photo']), (201, True))
        path = f"/api/v1/inbox/{made.data['id']}/photo/"
        self.assertEqual(self.api.get(path).status_code, 200)
        self.sign_in(CustomUser.objects.create_user(email='other@example.com', password='x'))
        self.assertEqual(self.api.get(path).status_code, 404)
        self.api.credentials()
        self.assertEqual(self.api.get(path).status_code, 401)
        self.sign_in(self.staff)
        self.assertEqual(self.api.get(path).status_code, 200)
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(f"/messages/photo/{made.data['id']}/").status_code, 200)
        self.client.logout()
        self.assertEqual(self.client.get(f"/messages/photo/{made.data['id']}/").status_code, 302)

    def test_only_real_photos_and_no_empty_messages(self):
        self.assertEqual(self.api.post('/api/v1/inbox/', {'text': ' '}).status_code, 400)
        fake = io.BytesIO(b'<script>alert(1)</script>')
        fake.name = 'x.png'
        self.assertEqual(self.api.post('/api/v1/inbox/', {'photo': fake}).status_code, 400)

    def test_the_doctors_photo_changes_everywhere(self):
        self.sign_in(self.staff)
        self.assertEqual(self.api.patch('/api/v1/staff/clinic/', {'doctor_photo': photo()}).status_code, 200)
        url = self.api.get('/api/v1/bootstrap/').data['clinic']['doctor_photo']
        self.assertIn('/media/clinic/', url)
        self.assertContains(self.client.get('/'), url[url.index('/media/'):])


class CareBase(RequestBase):
    def setUp(self):
        super().setUp()
        self.today = local_now().date()
        self.pet = Pet.objects.create(owner=self.user, name='Mini', species='Cat')

    def visit(self, **extra):
        return Appointment.objects.create(**{
            'user': self.user, 'pet_name': 'Mini', 'service_type': 'x', 'symptoms': 'x', 'appointment_date': self.today,
            'appointment_time': '17:00', 'status': 'COMPLETED', **extra})


@with_email
class ReminderTests(CareBase):
    def reminders(self):
        return Message.objects.filter(topic='REMINDER')

    def test_each_reminder_goes_out_once_and_again_after_a_change(self):
        visit = self.visit(status='CONFIRMED', appointment_date=self.today + DAY)
        self.visit(follow_up_date=self.today + 2 * DAY, pet_name='Leo')
        Vaccine.objects.create(user=self.user, pet=self.pet, pet_name='Mini', name='Rabies', next_due=self.today + 5 * DAY)
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(reminders.send_reminders(), 3)
        self.assertEqual(len(mail.outbox), 3)
        self.assertTrue(self.reminders().filter(text_bn__contains='জলাতঙ্ক').exists())
        self.assertEqual(reminders.send_reminders(), 0)
        Appointment.objects.filter(pk=visit.pk).update(appointment_date=self.today + 2 * DAY)
        self.assertEqual(reminders.send_reminders(self.today + DAY), 1)

    def test_who_is_not_reminded(self):
        self.visit(follow_up_date=self.today + DAY)
        self.visit(status='PENDING', appointment_date=self.today + DAY)  # already has a booking
        old = Vaccine.objects.create(user=self.user, pet=self.pet, pet_name='Mini', name='Rabies',
                                     given_on=self.today - 365 * DAY, next_due=self.today + DAY)
        Vaccine.objects.create(user=self.user, pet=self.pet, pet_name='Mini', name='rabies', given_on=self.today)
        self.assertEqual(reminders.send_reminders(), 0)
        old.delete()
        Vaccine.objects.create(user=self.user, pet=self.pet, pet_name='Mini', name='Deworming', next_due=self.today + DAY)
        CustomUser.objects.filter(pk=self.user.pk).update(reminders_on=False)
        self.assertEqual(reminders.send_reminders(), 0)

    def test_a_guest_gets_an_email(self):
        self.visit(user=None, owner_email='guest@example.com', follow_up_date=self.today + DAY)
        self.visit(user=None, owner_phone='01700000001', pet_name='Tom', follow_up_date=self.today + DAY)
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(reminders.send_reminders(), 1)
        self.assertEqual(mail.outbox[0].to, ['guest@example.com'])
        self.assertEqual(len(reminders.due_soon()), 2)

    @override_settings(DAILY_REMINDERS=True)
    def test_the_first_visitor_of_the_day_starts_them(self):
        self.visit(follow_up_date=self.today + DAY)
        noon = local_now().replace(hour=12)
        for hour, sent in ((7, 0), (12, 1), (13, 1)):
            with patch.object(reminders, '_checked_on', None), patch.object(reminders, 'local_now', return_value=noon.replace(hour=hour)):
                self.client.get('/privacy/')
            self.assertEqual(self.reminders().count(), sent)

    def test_vaccines_from_both_sides(self):
        mine = self.api.post('/api/v1/me/vaccines/', {'pet': self.pet.pk, 'name': 'Rabies', 'given_on': self.today.isoformat(),
                                                      'next_due': (self.today + 365 * DAY).isoformat()}, format='json')
        self.assertEqual(mine.status_code, 201, mine.data)
        self.assertEqual(self.api.post('/api/v1/me/vaccines/', {'pet': self.pet.pk, 'name': 'x', 'given_on': '2020-01-02',
                                                                'next_due': '2020-01-01'}, format='json').status_code, 400)
        visit = self.visit(pet=self.pet)
        self.assertEqual(self.api.post(f'/api/v1/staff/appointments/{visit.pk}/vaccines/', {'name': 'x'}).status_code, 403)
        self.sign_in(self.staff)
        made = self.api.post(f'/api/v1/staff/appointments/{visit.pk}/vaccines/', {'name': 'Cat flu (FVRCP)'}, format='json')
        self.assertEqual(made.data['vaccines'][0]['given_on'], self.today.isoformat())
        self.sign_in(self.user)
        self.assertEqual(len(self.api.get('/api/v1/me/vaccines/').data['results']), 2)
        self.assertEqual(self.api.delete(f"/api/v1/me/vaccines/{made.data['vaccines'][0]['id']}/").status_code, 404)
        self.assertEqual(self.api.delete(f"/api/v1/me/vaccines/{mine.data['id']}/").status_code, 204)
        other = Pet.objects.create(owner=self.staff, name='Not mine')
        self.assertEqual(self.api.post('/api/v1/me/vaccines/', {'pet': other.pk, 'name': 'x', 'given_on': '2020-01-02'}).status_code, 404)


class PrescriptionTests(CareBase):
    def test_the_pdf_opens_only_with_its_link(self):
        visit = self.visit(prescribed_medicines='সেফপেট ২০০\n<b>x</b>', doctor_advice='পানি দিন', weight_kg='3.5', temperature_c='38.5',
                           follow_up_date=self.today + DAY)
        for language in ('bn', 'en'):
            made = self.client.get(prescription_url(visit), {'lang': language})
            self.assertEqual((made['Content-Type'], made.content[:5]), ('application/pdf', b'%PDF-'))
            self.assertIn('no-store', made['Cache-Control'])
        self.assertEqual(self.client.get(prescription_url(visit)[:-3] + 'xx/').status_code, 404)
        self.assertEqual(prescription_url(self.visit()), '')
        url = prescription_url(visit)
        Appointment.objects.filter(pk=visit.pk).update(status='CANCELLED')
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_a_long_one_goes_on_the_next_page(self):
        visit = self.visit(prescribed_medicines='\n'.join(['Tablet, twice a day'] * 60))
        self.assertEqual(self.client.get(prescription_url(visit)).status_code, 200)


class PrivacyTests(CareBase):
    def test_deleting_an_account_leaves_no_trace_of_the_person(self):
        CustomUser.objects.filter(pk=self.user.pk).update(first_name='Rahima', phone='01712345678')
        self.user.refresh_from_db()
        self.user.set_password('secret-9x')
        self.user.save()
        done = self.visit(owner_name='Rahima', owner_phone='01712345678', symptoms='Rahima says Mini has fever, call 01712345678')
        coming = self.request()
        order = Order.objects.create(user=self.user, full_name='Rahima', phone='01712345678', email='r@example.com',
                                     shipping_address='House 5', subtotal=10, total_amount=10, status='DELIVERED')
        self.api.post('/api/v1/inbox/', {'text': 'hello', 'photo': photo()})
        stored = Message.objects.exclude(photo='').exclude(photo=None).get().photo
        self.assertEqual(self.api.post('/api/v1/me/delete/', {'proof': 'wrong'}).status_code, 400)
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.api.post('/api/v1/me/delete/', {'proof': 'secret-9x'}).status_code, 204)
        self.assertFalse(CustomUser.objects.filter(pk=self.user.pk).exists())
        self.assertFalse(stored.storage.exists(stored.name))
        for item in (done, coming, order):
            item.refresh_from_db()
            text = json.dumps({f.name: str(getattr(item, f.attname)) for f in item._meta.concrete_fields})
            for private in ('Rahima', '01712345678', 'House 5', 'Mini', 'r@example.com'):
                self.assertNotIn(private, text)
        self.assertEqual((coming.status, done.symptoms), ('CANCELLED', '[name] says [name] has fever, call [number]'))
        self.assertIn('Bookings cancelled: 1', Message.objects.get().text)

    def test_what_stops_a_deletion(self):
        order = Order.objects.create(user=self.user, full_name='x', phone='1', shipping_address='x', subtotal=1, total_amount=1, status='SHIPPED')
        self.user.set_unusable_password()
        self.user.save()
        self.assertEqual(self.api.post('/api/v1/me/delete/', {'proof': ''}).status_code, 400)
        self.assertIn('on its way', self.api.post('/api/v1/me/delete/', {'proof': self.user.email}).data['message'])
        order.delete()
        self.sign_in(self.staff)
        self.assertIn('admin', self.api.post('/api/v1/me/delete/', {'proof': 'x'}).data['message'])
        self.sign_in(self.user)
        self.assertEqual(self.api.post('/api/v1/me/delete/', {'proof': self.user.email.upper()}).status_code, 204)

    def test_the_website_way(self):
        self.user.set_password('secret-9x')
        self.user.save()
        self.client.force_login(self.user)
        for tab in ('pets', 'security', 'appointments'):
            self.assertEqual(self.client.get(f'/accounts/dashboard/?tab={tab}').status_code, 200)
        self.client.post('/accounts/choices/', {'research_ok': 'on'})
        self.user.refresh_from_db()
        self.assertEqual((self.user.research_ok, self.user.reminders_on), (True, False))
        self.assertRedirects(self.client.post('/accounts/delete/', {'proof': 'secret-9x'}), '/')
        self.assertFalse(CustomUser.objects.filter(pk=self.user.pk).exists())
        self.assertContains(self.client.get('/privacy/'), 'id="delete"')

    def test_consent_is_in_the_research_file(self):
        self.visit()
        self.visit(user=None, research_ok=True)
        self.visit(user=None)
        self.client.force_login(self.staff)
        rows = list(csv.DictReader(io.StringIO(self.client.get('/admin/results/research.csv').content.decode('utf-8-sig'))))
        self.assertEqual([r['consent'] for r in rows], ['no', 'yes', 'no'])
        self.api.patch('/api/v1/me/', {'research_ok': True}, format='json')
        rows = list(csv.DictReader(io.StringIO(self.client.get('/admin/results/research.csv').content.decode('utf-8-sig'))))
        self.assertEqual([r['consent'] for r in rows], ['yes', 'yes', 'no'])


class PushTests(RequestBase):
    def deliver(self, action, status=200):
        with override_settings(FIREBASE_SERVICE_ACCOUNT='{}'), patch.object(push, '_access', return_value=('p', 't')), \
                patch.object(push.requests, 'post') as post, self.captureOnCommitCallbacks(execute=True):
            post.return_value.status_code, post.return_value.ok = status, status == 200
            action()
        return [call.kwargs['json']['message'] for call in post.call_args_list]

    def test_each_phone_gets_its_own_language(self):
        self.api.post('/api/v1/me/device/', {'token': 'phone-1', 'language': 'bn'})
        self.api.post('/api/v1/me/device/', {'token': 'phone-2', 'language': 'en'})
        sent = {m['token']: m['notification']['body'] for m in self.deliver(lambda: self.request())}
        self.assertEqual(set(sent), {'phone-1', 'phone-2'})
        self.assertIn('অনুরোধ', sent['phone-1'])
        self.assertNotIn('অনুরোধ', sent['phone-2'])

    def test_the_clinic_hears_only_in_the_admin_app(self):
        keys = {'endpoint': 'https://push.example/1', 'keys': {'p256dh': 'k', 'auth': 'a'}}
        send = lambda url, data: self.client.post(url, json.dumps(data), content_type='application/json').status_code
        self.client.force_login(self.user)
        self.assertEqual(send('/admin/device/on/', keys), 403)
        self.client.force_login(self.staff)
        self.assertEqual(send('/admin/device/on/', {**keys, 'endpoint': 'http://10.0.0.1/'}), 400)
        self.assertEqual(send('/admin/device/on/', keys), 201)
        Browser.objects.create(user=self.user, endpoint='https://push.example/2', p256dh='k', auth='a')
        with patch('pywebpush.webpush') as webpush:
            phones = self.deliver(lambda: self.request())
        self.assertEqual(phones, [])
        (address, note), _ = webpush.call_args_list[0]
        self.assertEqual((webpush.call_count, address['endpoint']), (1, 'https://push.example/1'))
        self.assertIn('/admin/visits/', json.loads(note)['url'])
        self.assertEqual(send('/admin/device/off/', keys), 200)
        self.assertFalse(Browser.objects.filter(user=self.staff).exists())

    def test_a_real_browser_notification_is_encrypted_and_signed(self):
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        point = ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(
            serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
        code = lambda raw: base64.urlsafe_b64encode(raw).decode().rstrip('=')
        Browser.objects.create(user=self.staff, endpoint='https://push.example/1', p256dh=code(point), auth=code(b'0' * 16))
        with patch('requests.post') as post, self.captureOnCommitCallbacks(execute=True):
            post.return_value.status_code = 410
            self.api.post('/api/v1/inbox/', {'text': 'secret words'})
        call = post.call_args
        self.assertIn(web_push.public_key(), str(call.kwargs['headers']))
        self.assertNotIn('secret words', str(call.kwargs['data']))
        self.assertFalse(Browser.objects.exists())

    def test_a_phone_belongs_to_the_last_one_who_signed_in(self):
        self.api.post('/api/v1/me/device/', {'token': 'phone-1'})
        self.sign_in(self.staff)
        self.api.post('/api/v1/me/device/', {'token': 'phone-1'})
        self.assertEqual(Device.objects.get().user, self.staff)
        self.api.post('/api/v1/auth/logout/')
        self.assertFalse(Device.objects.exists())

    def test_a_removed_app_is_forgotten_and_nothing_breaks(self):
        Device.objects.create(user=self.user, token='gone')
        self.deliver(lambda: self.request(), status=404)
        self.assertFalse(Device.objects.exists())
        Device.objects.create(user=self.user, token='gone')
        with override_settings(FIREBASE_SERVICE_ACCOUNT='not json'), self.captureOnCommitCallbacks(execute=True):
            self.request('16:00')
        self.assertTrue(Device.objects.exists())
