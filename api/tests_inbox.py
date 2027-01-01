"""Messages, answers to booking requests, codes by email, Google sign-in and what stays private."""
import csv
import io
import re
from datetime import datetime, time, timedelta
from unittest.mock import patch

from django.core import mail
from django.test import override_settings
from django.utils import timezone
from rest_framework.authtoken.models import Token

from accounts.models import CustomUser, EmailCode
from appointments.models import Appointment, DoctorSchedule
from appointments.services import get_slots, local_now
from inbox.models import Message

from .tests import Base, photo

SURGERY = 'Spay or neuter surgery'  # 90 minutes
with_email = override_settings(EMAIL_HOST='smtp.test', EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')


class RequestBase(Base):
    def setUp(self):
        super().setUp()
        self.day = local_now().date() + timedelta(days=2)
        DoctorSchedule.objects.update(start_time=time(10), end_time=time(20), slot_duration_minutes=30, is_available=True)
        self.sign_in(self.user)

    def request(self, at='11:00', **extra):
        made = self.api.post('/api/v1/appointments/', {
            'date': self.day.isoformat(), 'time': at, 'pet_name': 'Mini', 'service_type': SURGERY, 'symptoms': 'x', 'owner_phone': '01711000077', **extra},
            format='json')
        self.assertEqual(made.status_code, 201, made.data)
        return Appointment.objects.get(booking_id=made.data['booking_id'])

    def answer(self, visit, action, **data):
        self.sign_in(self.staff)
        done = self.api.post(f'/api/v1/staff/appointments/{visit.pk}/answer/', {'action': action, **data}, format='json')
        self.sign_in(self.user)
        return done

    def offer(self, visit, at='15:00', **extra):
        done = self.answer(visit, 'offer', date=self.day.isoformat(), time=at, **extra)
        self.assertEqual(done.status_code, 200, done.data)
        return done

    def texts(self, user=None):
        return [m.text for m in Message.objects.for_customer(user or self.user)]


class RequestTests(RequestBase):
    def test_accepting_a_request_tells_the_owner(self):
        visit = self.request()
        self.assertEqual(Message.objects.unread_by_clinic().get().visit, visit)
        self.assertEqual(self.answer(visit, 'accept').data['status'], 'CONFIRMED')
        self.assertIn('is confirmed', self.texts()[0])
        self.assertIn('নিশ্চিত', Message.objects.for_customer(self.user)[0].text_bn)
        self.assertEqual(self.answer(visit, 'accept').status_code, 400)

    def test_another_time_is_held_until_the_owner_accepts_it(self):
        visit = self.request()
        shown = self.offer(visit, note='No food after 8').data
        self.assertEqual((shown['status'], shown['offered_display'], shown['has_offer']), ('PENDING', '03:00 PM', True))
        self.assertIn('No food after 8', self.texts()[0])
        self.assertTrue(self.api.get('/api/v1/inbox/').data[0]['has_offer'])
        free = [s['time'] for s in get_slots(self.day, kind='SURGERY', minutes=90) if s['is_available']]
        self.assertNotIn('15:00', free)  # nobody else can take it meanwhile
        self.assertNotIn('14:00', free)
        self.assertIn('16:30', free)
        done = self.api.post(f'/api/v1/me/appointments/{visit.booking_id}/accept/')
        self.assertEqual((done.data['status'], done.data['appointment_time'], done.data['has_offer']), ('CONFIRMED', '15:00', False))
        self.assertIn('the owner accepted', Message.objects.unread_by_clinic().first().text)
        self.assertEqual(self.api.post(f'/api/v1/me/appointments/{visit.booking_id}/accept/').status_code, 400)

    def test_the_owner_can_say_no_or_move_it_and_the_time_is_free_again(self):
        visit = self.request()
        self.offer(visit)
        self.assertEqual(self.api.post(f'/api/v1/me/appointments/{visit.booking_id}/decline/').data['status'], 'PENDING')
        self.offer(visit)
        moved = self.api.post(f'/api/v1/me/appointments/{visit.booking_id}/reschedule/',
                              {'date': self.day.isoformat(), 'time': '17:00'}, format='json')
        self.assertEqual((moved.data['appointment_time'], moved.data['has_offer']), ('17:00', False))
        self.assertIn('15:00', [s['time'] for s in get_slots(self.day, kind='SURGERY', minutes=90) if s['is_available']])

    def test_an_offer_that_was_taken_cannot_be_accepted(self):
        visit = self.request()
        self.offer(visit)
        self.sign_in(self.staff)
        self.api.post('/api/v1/staff/appointments/', {
            'service_type': 'General Health Checkup', 'status': 'CONFIRMED', 'date': self.day.isoformat(), 'time': '15:30'}, format='json')
        self.sign_in(self.user)
        self.assertEqual(self.api.post(f'/api/v1/me/appointments/{visit.booking_id}/accept/').status_code, 400)
        visit.refresh_from_db()
        self.assertEqual((visit.status, visit.appointment_time), ('PENDING', time(11)))

    def test_bad_answers_are_refused(self):
        visit = self.request()
        yesterday = (local_now().date() - timedelta(days=1)).isoformat()
        for data in ({'date': yesterday, 'time': '10:00'}, {'time': '10:00'}, {'date': self.day.isoformat(), 'time': 'x'},
                     {'date': self.day.isoformat(), 'time': '11:00'}):
            self.assertEqual(self.answer(visit, 'offer', **data).status_code, 400, data)
        self.assertEqual(self.answer(visit, 'explode').status_code, 400)
        self.assertEqual(self.answer(visit, 'refuse', note='The doctor is away').data['status'], 'CANCELLED')
        self.assertIn('The doctor is away', self.texts()[0])
        self.assertEqual(self.answer(visit, 'accept').status_code, 400)
        self.sign_in(self.user)
        self.assertEqual(self.api.post(f'/api/v1/staff/appointments/{visit.pk}/answer/', {'action': 'accept'}).status_code, 403)

    def test_nobody_answers_for_another_owner(self):
        visit = self.request()
        self.offer(visit)
        self.sign_in(CustomUser.objects.create_user(email='other@example.com', password='other-Pass-1'))
        self.assertEqual(self.api.post(f'/api/v1/me/appointments/{visit.booking_id}/accept/').status_code, 404)

    def test_the_web_pages_do_the_same(self):
        visit = self.request()
        self.client.force_login(self.staff)
        self.assertContains(self.client.get(f'/admin/visits/{visit.pk}/'), 'Accept this time')
        self.assertContains(self.client.get('/admin/visits/?scope=request'), 'Mini')
        self.client.post(f'/admin/visits/{visit.pk}/answer/', {
            'action': 'offer', 'date': self.day.isoformat(), 'time': '15:00', 'note': 'Bring the old report'})
        self.assertContains(self.client.get(f'/admin/visits/{visit.pk}/'), 'Waiting for the owner')
        self.client.force_login(self.user)
        self.assertContains(self.client.get('/accounts/dashboard/?tab=appointments'), 'Bring the old report')
        self.assertContains(self.client.get('/messages/'), 'Accept this time')
        self.client.post(f'/appointments/{visit.booking_id}/accept/')
        visit.refresh_from_db()
        self.assertEqual((visit.status, visit.appointment_time), ('CONFIRMED', time(15)))
        self.assertNotContains(self.client.get('/messages/'), 'Accept this time')

    def test_editing_a_visit_tells_the_owner_only_when_something_changed(self):
        visit = self.request()
        before = len(self.texts())
        self.sign_in(self.staff)
        url = f'/api/v1/staff/appointments/{visit.pk}/manage/'
        self.api.post(url, {'diagnosis': 'Fever'}, format='json')
        self.assertEqual(len(self.texts()), before)
        self.api.post(url, {'status': 'CONFIRMED', 'time': '12:00'}, format='json')
        self.assertIn('12:00 PM', self.texts()[0])
        self.assertEqual(len(self.texts()), before + 1)


class MessageTests(RequestBase):
    def test_a_conversation(self):
        self.assertEqual(self.api.post('/api/v1/inbox/', {'text': '  '}).status_code, 400)
        self.assertEqual(self.api.post('/api/v1/inbox/', {'text': 'My cat is not eating'}).status_code, 201)
        self.sign_in(self.staff)
        self.assertEqual(self.api.get('/api/v1/inbox/count/').data['clinic_unread'], 1)
        talk = self.api.get('/api/v1/staff/inbox/').data['talks'][0]
        self.assertEqual((talk['person']['id'], talk['unread'], talk['text']), (self.user.pk, 1, 'My cat is not eating'))
        self.assertEqual(len(self.api.get(f'/api/v1/staff/inbox/{self.user.pk}/').data['lines']), 1)
        self.assertEqual(self.api.get('/api/v1/inbox/count/').data['clinic_unread'], 0)
        self.api.post(f'/api/v1/staff/inbox/{self.user.pk}/', {'text': 'Please bring her today'})
        self.sign_in(self.user)
        self.assertEqual(self.api.get('/api/v1/inbox/count/').data, {'unread': 1})
        self.assertEqual(self.api.get('/api/v1/inbox/').data[0]['text'], 'Please bring her today')
        self.assertEqual(self.api.get('/api/v1/inbox/count/').data, {'unread': 0})

    def test_messages_are_private(self):
        self.api.post('/api/v1/inbox/', {'text': 'secret words'})
        self.request()
        other = CustomUser.objects.create_user(email='other@example.com', password='other-Pass-1')
        self.sign_in(other)
        self.assertEqual(self.api.get('/api/v1/inbox/').data, [])
        for url in ('/api/v1/staff/inbox/', f'/api/v1/staff/inbox/{self.user.pk}/'):
            self.assertEqual(self.api.get(url).status_code, 403)
        self.client.force_login(other)
        self.assertNotContains(self.client.get('/messages/'), 'secret words')
        for url in ('/admin/messages/', f'/admin/messages/{self.user.pk}/', '/admin/results/research.csv'):
            self.assertEqual(self.client.get(url).status_code, 403)
        self.client.logout()
        self.api.credentials()
        self.assertEqual(self.api.get('/api/v1/inbox/').status_code, 401)
        self.assertEqual(self.client.get('/messages/').status_code, 302)
        self.assertEqual(self.client.get('/messages/count/').json(), {'unread': 0})

    def test_the_clinic_alert_never_shows_in_the_owners_inbox(self):
        self.request()
        self.assertTrue(all('No contact' not in t and 'New surgery request' not in t for t in self.texts()))
        self.sign_in(self.staff)
        alerts = self.api.get('/api/v1/staff/inbox/').data['alerts']
        self.assertIn('New surgery request', alerts[0]['text'])
        self.api.post('/api/v1/staff/inbox/', {'id': alerts[0]['id']})
        self.assertEqual(self.api.get('/api/v1/staff/summary/').data['unread'], 0)

    def test_web_conversation_escapes_what_people_write(self):
        self.client.force_login(self.user)
        self.client.post('/messages/', {'text': '<script>alert(1)</script>'})
        self.assertNotContains(self.client.get('/messages/'), '<script>alert(1)')
        self.client.force_login(self.staff)
        self.assertContains(self.client.get('/admin/messages/'), 'data-unread')
        page = self.client.get(f'/admin/messages/{self.user.pk}/')
        self.assertContains(page, '&lt;script&gt;alert(1)')
        self.client.post(f'/admin/messages/{self.user.pk}/', {'text': 'Hello from the clinic'})
        self.assertEqual(self.texts()[0], 'Hello from the clinic')

    def test_too_many_messages_wait(self):
        for n in range(40):
            Message.objects.create(user=self.user, sender=self.user, to_clinic=True, text=str(n))
        self.assertEqual(self.api.post('/api/v1/inbox/', {'text': 'one more'}).status_code, 400)

    @with_email
    def test_emails_reach_the_clinic_and_the_owner(self):
        with self.captureOnCommitCallbacks(execute=True):
            visit = self.request()
            self.api.post('/api/v1/inbox/', {'text': 'Is Friday open?'})
        self.assertEqual([m.to for m in mail.outbox], [['professorsvetandpetcare@gmail.com']] * 2)
        self.assertIn('New surgery request', mail.outbox[0].subject)
        mail.outbox.clear()
        with self.captureOnCommitCallbacks(execute=True):
            self.offer(visit)
            self.order(user=None)
        self.assertEqual(mail.outbox[0].to, ['rima@example.com'])
        self.assertIn('another time', mail.outbox[0].body)
        self.assertIn('New order', mail.outbox[1].subject)

    @with_email
    def test_a_broken_mail_server_does_not_break_the_page(self):
        with patch('django.core.mail.message.EmailMessage.send', side_effect=OSError('no route')):
            with self.assertLogs('inbox.mail', 'WARNING'), self.captureOnCommitCallbacks(execute=True):
                self.assertEqual(self.api.post('/api/v1/inbox/', {'text': 'hi'}).status_code, 201)

    def test_order_and_payment_updates(self):
        order = self.order(payment_method='BKASH', transaction_id='TRX1234567').data
        self.sign_in(self.staff)
        self.api.post(f"/api/v1/staff/orders/{order['id']}/manage/", {'payment_status': 'PAID', 'status': 'SHIPPED'}, format='json')
        texts = ' '.join(self.texts())
        for words in ('We received your order', 'is on its way', 'We received the payment'):
            self.assertIn(words, texts)


@with_email
class CodeTests(Base):
    def ask(self, credential='rima@example.com', purpose='LOGIN'):
        mail.outbox.clear()
        with self.captureOnCommitCallbacks(execute=True):
            answer = self.api.post('/api/v1/auth/code/', {'credential': credential, 'purpose': purpose})
        self.assertEqual(answer.status_code, 200, answer.data)
        self.answered = answer.data
        return re.search(r'\d{6}', mail.outbox[0].subject)[0] if mail.outbox else ''

    def enter(self, code, credential='rima@example.com'):
        return self.api.post('/api/v1/auth/code/login/', {'credential': credential, 'code': code})

    def test_log_in_with_a_code_once(self):
        code = self.ask('+8801711000001')
        self.assertNotIn(code, str(EmailCode.objects.values()))
        done = self.enter(code)
        self.assertEqual((done.status_code, done.data['user']['is_verified']), (200, True))
        self.assertEqual(self.enter(code).status_code, 400)

    def test_wrong_old_and_foreign_codes(self):
        code = self.ask()
        wrong = f'{(int(code) + 1) % 10 ** 6:06d}'
        for _ in range(5):
            self.assertEqual(self.enter(wrong).status_code, 400)
        self.assertEqual(self.enter(code).status_code, 400)  # five wrong tries end this code
        EmailCode.objects.all().delete()
        code = self.ask(purpose='RESET')
        self.assertEqual(self.enter(code).status_code, 400)  # a password code does not log in
        EmailCode.objects.all().delete()
        code = self.ask()
        EmailCode.objects.update(created_at=timezone.now() - timedelta(minutes=11))
        self.assertEqual(self.enter(code).status_code, 400)

    def test_nobody_learns_which_accounts_exist(self):
        self.ask()
        known = self.answered
        self.assertEqual(self.ask('nobody@example.com'), '')
        self.assertEqual(self.answered, known)
        self.assertEqual(self.ask(), '')  # and a second code within a minute is not sent

    def test_new_password_signs_out_other_phones(self):
        old = Token.objects.create(user=self.user).key
        code = self.ask(purpose='RESET')
        data = {'credential': 'rima@example.com', 'code': code, 'new_password': '123'}
        self.assertEqual(self.api.post('/api/v1/auth/code/reset/', data).status_code, 400)
        done = self.api.post('/api/v1/auth/code/reset/', {**data, 'new_password': 'brand-New-88'})
        self.assertEqual(done.status_code, 200, done.data)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password('brand-New-88'))
        self.assertFalse(Token.objects.filter(key=old).exists())

    def test_forgot_password_on_the_website(self):
        with self.captureOnCommitCallbacks(execute=True):
            page = self.client.post('/accounts/password-reset/', {'credential': 'rima@example.com'})
        self.assertContains(page, 'one-time-code')
        code = re.search(r'\d{6}', mail.outbox[0].subject)[0]
        self.client.post('/accounts/password-reset/', {
            'credential': 'rima@example.com', 'code': '000000' if code != '000000' else '1', 'new_password': 'hacked-Pass-1'})
        self.user.refresh_from_db()
        self.assertFalse(self.user.check_password('hacked-Pass-1'))
        done = self.client.post('/accounts/password-reset/', {
            'credential': 'rima@example.com', 'code': code, 'new_password': 'brand-New-88', 'remember_me': 'on'})
        self.assertRedirects(done, '/accounts/dashboard/')
        self.assertEqual(self.client.session.get_expiry_age(), 60 * 60 * 24 * 30)

    def test_somebody_elses_account_with_my_email_loses_its_password(self):
        self.enter(self.ask())  # proves the inbox; the account was never confirmed before
        self.user.refresh_from_db()
        self.assertFalse(self.user.has_usable_password())

    @override_settings(EMAIL_HOST='')
    def test_without_email_the_option_is_hidden(self):
        self.assertFalse(self.api.get('/api/v1/bootstrap/').data['sign_in']['email_code'])
        self.assertEqual(self.api.post('/api/v1/auth/code/', {'credential': 'rima@example.com'}).status_code, 400)
        self.assertNotContains(self.client.get('/accounts/login/'), 'email code')


@override_settings(GOOGLE_CLIENT_ID='test-client')
class GoogleTests(Base):
    def google(self, **claims):
        with patch('accounts.google._verify', return_value={
                'email': 'New.Person@gmail.com', 'email_verified': True, 'given_name': 'New', 'family_name': 'Person', **claims}):
            return self.api.post('/api/v1/auth/google/', {'id_token': 'x'})

    def test_a_new_person_gets_an_account_and_comes_back_to_it(self):
        first, again = self.google(), self.google()
        self.assertEqual((first.status_code, first.data['user']['full_name']), (200, 'New Person'))
        self.assertEqual(first.data['user']['id'], again.data['user']['id'])
        self.assertFalse(first.data['user']['is_staff'])

    def test_what_google_does_not_confirm_is_refused(self):
        self.assertEqual(self.google(email_verified=False).status_code, 400)
        self.assertEqual(self.api.post('/api/v1/auth/google/', {'id_token': 'forged'}).status_code, 400)
        with override_settings(GOOGLE_CLIENT_ID=''):
            self.assertEqual(self.google().status_code, 400)
        self.staff.delete()
        self.assertEqual(self.google(email='professorsvetandpetcare@gmail.com').status_code, 400)

    def test_an_existing_account_is_used_and_the_admin_keeps_its_password(self):
        self.assertEqual(self.google(email='rima@example.com').data['user']['id'], self.user.pk)
        password = self.staff.password
        self.assertTrue(self.google(email='professorsvetandpetcare@gmail.com').data['user']['is_staff'])
        self.staff.refresh_from_db()
        self.assertEqual(self.staff.password, password)

    def test_the_website_button(self):
        self.assertContains(self.client.get('/accounts/login/'), 'google-button')
        with patch('accounts.google._verify', return_value={'email': 'rima@example.com', 'email_verified': True}):
            self.assertEqual(self.client.post('/accounts/google/?next=/shop/', {'credential': 'x'}).url, '/shop/')
        self.assertEqual(self.client.get('/accounts/google/').status_code, 405)


class PrivacyTests(Base):
    def test_an_invoice_opens_only_for_the_person_who_ordered(self):
        self.client.get(f'/shop/product/{self.toy.slug}/')
        order = self.order().data['order_number']
        url = f'/shop/order/confirmation/{order}/'
        self.assertEqual(self.client.get(url).status_code, 404)
        session = self.client.session
        session['orders'] = [order]
        session.save()
        self.assertEqual(self.client.get(url).status_code, 200)

    def test_pages_of_a_logged_in_person_are_never_stored(self):
        self.assertNotIn('no-store', self.client.get('/').get('Cache-Control', ''))
        self.client.force_login(self.user)
        for url in ('/', '/accounts/dashboard/', '/messages/'):
            self.assertIn('no-store', self.client.get(url)['Cache-Control'], url)
        self.sign_in(self.user)
        self.assertIn('no-store', self.api.get('/api/v1/me/')['Cache-Control'])

    def test_photo_when_opening_an_account(self):
        for name, page in (('web', self.client), ('app', self.api)):
            data = {'full_name': 'Nila', 'email': f'{name}@example.com', 'phone': '01811000003' if name == 'web' else '01811000004',
                    'password': 'nila-Pass-9', 'avatar': photo('my-real-name.png')}
            url = '/accounts/register/' if name == 'web' else '/api/v1/auth/register/'
            answer = page.post(url, {**data, 'confirm_password': data['password']})
            self.assertIn(answer.status_code, (201, 302), getattr(answer, 'data', ''))
            user = CustomUser.objects.get(email=f'{name}@example.com')
            self.assertTrue(user.avatar)
            self.assertNotIn('my-real-name', user.avatar.name)
            user.avatar.delete()

    def test_research_file_has_the_treatment_but_nobody_in_it(self):
        Appointment.objects.create(
            user=self.user, owner_name='Rima Khatun', owner_phone='01711000001', owner_email='rima@example.com',
            owner_address='Kazihata', pet_name='Mini', pet_species='Cat', service_type='Checkup', status='COMPLETED',
            appointment_date=timezone.localdate(), appointment_time=time(11), diagnosis='Fever', weight_kg='3.50',
            temperature_c='39.4', outcome='RECOVERED', tests='=2+2',
            symptoms='Rima says Mini vomits. Call 01711-000 001 or rima@example.com')
        self.client.force_login(self.staff)
        text = self.client.get('/admin/results/research.csv').content.decode('utf-8-sig')
        for private in ('Rima', 'Mini', '01711', 'rima@', 'Kazihata', 'APT-'):
            self.assertNotIn(private, text)
        row = next(csv.DictReader(io.StringIO(text)))
        self.assertEqual((row['species'], row['diagnosis'], row['weight_kg'], row['temperature_c'], row['outcome']),
                         ('Cat', 'Fever', '3.50', '39.4', 'recovered'))
        self.assertEqual(row['tests'], "'=2+2")
        self.assertEqual(row['month'], f'{datetime.now():%Y-%m}')

    def test_measurements_are_checked(self):
        self.sign_in(self.staff)
        for bad in ({'weight_kg': 'heavy'}, {'weight_kg': '-1'}, {'temperature_c': '99'}, {'follow_up_date': '2027-02-31'}):
            self.assertEqual(self.api.post('/api/v1/staff/appointments/', {
                'service_type': 'General Health Checkup', **bad}, format='json').status_code, 400, bad)
        done = self.api.post('/api/v1/staff/appointments/', {
            'service_type': 'General Health Checkup', 'weight_kg': '4.2', 'temperature_c': '', 'vaccinated': 'YES',
            'follow_up_date': '2027-05-01'}, format='json').data
        self.assertEqual((done['weight_kg'], done['temperature_c'], done['vaccinated'], done['follow_up_date']),
                         ('4.20', None, 'YES', '2027-05-01'))
