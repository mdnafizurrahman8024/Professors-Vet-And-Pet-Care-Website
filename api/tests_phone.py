"""Accounts need a phone number and an email, the code the clinic reads out, and reminders the day before."""
import re
from datetime import timedelta

from django.core import mail
from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from accounts.backends import clean_number
from accounts.models import CustomUser, EmailCode
from appointments import reminders
from appointments.models import Appointment, Vaccine
from appointments.services import local_now, visits_of
from inbox.models import Device, Message

DAY = timedelta(days=1)
BACKEND = 'accounts.backends.EmailOrPhoneBackend'


@override_settings(ADMIN_EMAILS=['admin@example.com'], EMAIL_HOST='smtp.test', EMAIL_IN_BACKGROUND=False)
class PhoneTests(TestCase):
    def setUp(self):
        cache.clear()
        self.api = APIClient()
        self.today = local_now().date()
        self.admin = CustomUser.objects.create_user(email='admin@example.com', password='x-admin-44', is_staff=True)

    def owner(self, phone='01712345678', **more):
        return CustomUser.objects.create_user(phone=phone, password='mini-Pass-9', first_name='Rima', **more)

    def sign_up(self, **data):
        return self.api.post('/api/v1/auth/register/', {'full_name': 'Rima', 'password': 'mini-Pass-9', **data}, format='json')

    def test_one_way_of_writing_a_number(self):
        for text in ('01712345678', '+8801712345678', '8801712345678', '01712-345 678', '০১৭১২৩৪৫৬৭৮'):
            self.assertEqual(clean_number(text), '01712345678', text)
        self.assertEqual(clean_number('+44 20 7946 0958'), '+442079460958')
        for text in ('', '017', '0171234567', '01212345678', 'rima', '1712345678', '+88012', '01712345678x9'):
            self.assertIsNone(clean_number(text), text)

    def test_sign_up_needs_both_and_either_one_logs_in(self):
        made = self.sign_up(phone='+880 1712-345678', email='Rima@example.com')
        self.assertEqual(made.status_code, 201, made.data)
        self.assertEqual((made.data['user']['phone'], made.data['user']['email']), ('01712345678', 'rima@example.com'))
        for credential in ('rima@example.com', '01712345678', '+8801712345678', '০১৭১২৩৪৫৬৭৮'):
            self.assertEqual(self.api.post('/api/v1/auth/login/', {'username': credential, 'credential': credential, 'email': credential,
                                                                  'password': 'mini-Pass-9'}, format='json').status_code, 200, credential)
        self.assertIn('already exists', self.sign_up(phone='8801712345678', email='b@example.com').data['message'])
        self.assertIn('11 digits', self.sign_up(phone='0171', email='b@example.com').data['message'])
        self.assertIn('WhatsApp number', self.sign_up(email='b@example.com').data['message'])
        self.assertIn('give an email', self.sign_up(phone='01812345678').data['message'])
        self.assertFalse(CustomUser.objects.filter(email='b@example.com').exists())

    def test_the_website_form(self):
        self.assertContains(self.client.get('/accounts/register/'), 'Phone or WhatsApp number')
        sent = {'full_name': 'Rima A', 'phone': '01812345678', 'email': 'rima@example.com', 'password': 'mini-Pass-9', 'confirm_password': 'mini-Pass-9'}
        for left_out in ('phone', 'email'):
            self.assertEqual(self.client.post('/accounts/register/', {**sent, left_out: ''}).status_code, 200, left_out)
        self.assertFalse(CustomUser.objects.exclude(pk=self.admin.pk).exists())
        self.assertEqual(self.client.post('/accounts/register/', sent).status_code, 302)
        self.assertEqual(int(self.client.session['_auth_user_id']), CustomUser.objects.get(phone='01812345678').pk)
        profile = {'update_profile': 1, 'first_name': 'R', 'last_name': 'A', 'email': 'rima@example.com', 'phone': '01912345678', 'city': 'R'}
        for left_out in ('phone', 'email'):
            page = self.client.post('/accounts/dashboard/', {**profile, left_out: ''})
            self.assertContains(page, 'Please give a')
        self.assertTrue(CustomUser.objects.filter(phone='01812345678', email='rima@example.com').exists())
        self.client.post('/accounts/dashboard/', profile)
        self.assertTrue(CustomUser.objects.filter(phone='01912345678', email='rima@example.com').exists())

    def test_an_older_account_is_asked_for_what_is_missing(self):
        for user, words in ((self.owner(), 'Add your email below'),
                            (CustomUser.objects.create_user(email='g@example.com', password='x'), 'Add your phone or WhatsApp number below')):
            self.client.force_login(user, backend=BACKEND)
            self.assertContains(self.client.get('/accounts/dashboard/'), words)
        self.client.force_login(self.admin, backend=BACKEND)
        self.assertNotContains(self.client.get('/accounts/dashboard/'), 'WhatsApp number below')

    def test_many_owners_without_an_email(self):
        owners = [self.owner('01712345678'), self.owner('01812345678')]
        self.client.force_login(self.admin, backend=BACKEND)
        for user in owners:
            sent = self.client.post(f'/admin/customers/{user.pk}/', {
                'first_name': 'Changed', 'last_name': '', 'phone': user.phone, 'is_active': 'on'})
            self.assertEqual(sent.status_code, 302)
        self.assertEqual(CustomUser.objects.filter(email=None, first_name='Changed').count(), 2)

    def test_the_profile_in_the_app(self):
        user = self.owner()
        self.api.force_authenticate(user)
        self.assertEqual(self.api.patch('/api/v1/me/', {'reminders_on': True}, format='json').status_code, 200)  # not about contact
        self.assertIn('give an email', self.api.patch('/api/v1/me/', {'phone': '01712345678', 'email': ''}, format='json').data['message'])
        saved = self.api.patch('/api/v1/me/', {'full_name': 'Rima K', 'phone': '01712345678', 'email': 'rima@example.com'}, format='json')
        self.assertEqual((saved.status_code, saved.data['full_name']), (200, 'Rima K'))
        self.assertIn('WhatsApp number', self.api.patch('/api/v1/me/', {'phone': ''}, format='json').data['message'])
        self.api.force_authenticate(self.admin)
        self.assertEqual(self.api.patch('/api/v1/me/', {'phone': ''}, format='json').status_code, 200)

    def test_a_username_cannot_stand_in_for_a_number(self):
        CustomUser.objects.create_user(email='01712345678@example.com', password='other-Pass-9')
        user = self.owner()
        self.assertEqual(self.client.post('/accounts/login/', {'login_credential': '01712345678', 'password': 'mini-Pass-9'}).status_code, 302)
        self.assertEqual(int(self.client.session['_auth_user_id']), user.pk)

    def test_the_clinic_reads_out_a_code(self):
        user = self.owner(email='someone@example.com')
        token = Token.objects.create(user=user)
        self.client.force_login(self.admin, backend=BACKEND)
        page = self.client.post(f'/admin/customers/{user.pk}/code/')
        code = re.search(r'translate="no">(\d{6})<', page.content.decode())[1]
        self.assertNotIn(code, str(EmailCode.objects.values()))
        login = self.api.post('/api/v1/auth/code/login/', {'credential': user.phone, 'code': code}, format='json')
        self.assertGreaterEqual(login.status_code, 400)  # it only sets a new password
        done = self.api.post('/api/v1/auth/code/reset/', {'credential': user.phone, 'code': code, 'new_password': 'fresh-Pass-9'}, format='json')
        self.assertEqual(done.status_code, 200, done.data)
        user.refresh_from_db()
        self.assertTrue(user.check_password('fresh-Pass-9'))
        self.assertFalse(user.is_verified)  # nobody proved the email, so its older visits stay out of this account
        self.assertFalse(Token.objects.filter(key=token.key).exists())
        again = self.api.post('/api/v1/auth/code/reset/', {'credential': user.phone, 'code': code, 'new_password': 'third-Pass-9'}, format='json')
        self.assertGreaterEqual(again.status_code, 400)

    def test_the_code_on_the_website(self):
        user = self.owner()
        self.client.force_login(self.admin, backend=BACKEND)
        code = re.search(r'translate="no">(\d{6})<', self.client.post(f'/admin/customers/{user.pk}/code/').content.decode())[1]
        self.assertEqual(self.client.get(f'/admin/customers/{user.pk}/code/').status_code, 405)
        self.assertEqual(self.client.post(f'/admin/customers/{self.admin.pk}/code/').status_code, 404)
        self.client.logout()
        self.assertEqual(self.client.post(f'/admin/customers/{user.pk}/code/').status_code, 302)
        page = self.client.post('/accounts/password-reset/', {'credential': user.phone, 'have_code': '1'})
        self.assertContains(page, 'The clinic' if b'The clinic' in page.content else 'the clinic gave you')
        self.assertEqual(mail.outbox, [])
        self.client.post('/accounts/password-reset/', {'credential': user.phone, 'by_clinic': '1', 'code': code, 'new_password': 'fresh-Pass-9'})
        self.assertEqual(int(self.client.session['_auth_user_id']), user.pk)

    def test_the_clinic_decides_whose_visit_it_is(self):
        user = self.owner()
        visit = Appointment.objects.create(pet_name='Mini', service_type='x', appointment_date=self.today, appointment_time='17:00',
                                           symptoms='x', status='COMPLETED', owner_phone='+8801712345678')
        Vaccine.objects.create(visit=visit, pet_name='Mini', name='Rabies', next_due=self.today + DAY, by_clinic=True)
        self.assertEqual(list(visits_of(user)), [])  # the same number alone opens nothing
        self.client.force_login(self.admin, backend=BACKEND)
        self.assertContains(self.client.get(f'/admin/visits/{visit.pk}/'), 'name="link_account"')
        sent = {'service_type': 'x', 'date': self.today.isoformat(), 'time': '17:00', 'owner_phone': '+8801712345678', 'status': 'COMPLETED'}
        self.client.post(f'/admin/visits/{visit.pk}/', sent)
        self.assertEqual(list(visits_of(user)), [])
        self.client.post(f'/admin/visits/{visit.pk}/', {**sent, 'link_account': '1'})
        self.assertEqual([v.pk for v in visits_of(user)], [visit.pk])
        self.assertEqual(Vaccine.objects.get().user, user)
        self.assertNotContains(self.client.get(f'/admin/visits/{visit.pk}/'), 'name="link_account"')

    def test_reminders_go_the_day_before(self):
        user = self.owner()
        for days in (1, 2, 7):
            Vaccine.objects.create(user=user, pet_name='Mini', name=f'V{days}', next_due=self.today + days * DAY)
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(reminders.send_reminders(self.today), 1)
            self.assertEqual(reminders.send_reminders(self.today), 0)
        self.assertEqual(Message.objects.filter(user=user, topic='REMINDER').count(), 1)
        rows = {r['what']: r for r in reminders.due_soon()}
        self.assertEqual((rows['V1']['way'], rows['V1']['told'], rows['V2']['told']), ('inbox', True, False))
        Device.objects.create(user=user, token='t')
        self.assertEqual(reminders.due_soon()[0]['way'], 'app')

    def test_the_clinic_is_asked_to_call_the_day_before(self):
        for days in (1, 5):
            visit = Appointment.objects.create(pet_name='Mini', service_type='x', appointment_date=self.today - DAY, appointment_time='17:00',
                                               symptoms='x', status='COMPLETED', owner_phone='01712345678')
            Vaccine.objects.create(visit=visit, pet_name='Mini', name='Rabies', next_due=self.today + days * DAY)
        self.assertEqual([r['call_now'] for r in reminders.due_soon()], [True, False])

    def test_footer_and_doctor_card(self):
        page = self.client.get('/')
        for text in ('Md Nafizur Rahman', 'https://mdnafizurrahman8024.github.io/', 'linkedin.com/in/md-nafizur-rahman-ru',
                     'https://github.com/mdnafizurrahman8024', 'Treatment at the chamber'):
            self.assertContains(page, text)
