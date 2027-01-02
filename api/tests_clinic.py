"""Surgery booking, optional contact details, reviews, walk-in patients, counter sales and results."""
from accounts.models import CustomUser
from datetime import time, timedelta

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from appointments.models import Appointment, DoctorSchedule, Service
from appointments.services import get_slots, local_now
from community.models import Review
from core.models import ClinicInfo
from shop.models import Order, Product

from .tests import Base, photo
from .tests_admin import as_sent


class SurgeryBookingTests(Base):
    SURGERY = 'Spay or neuter surgery'  # 90 minutes

    def setUp(self):
        super().setUp()
        self.day = local_now().date() + timedelta(days=1)
        DoctorSchedule.objects.filter(kind='SURGERY').update(
            start_time=time(10), end_time=time(18), slot_duration_minutes=30, is_available=True)
        DoctorSchedule.objects.filter(kind='VISIT').update(
            start_time=time(16), end_time=time(20), slot_duration_minutes=20)

    def book(self, at, service=SURGERY, **extra):
        return self.api.post('/api/v1/appointments/', {
            'date': self.day.isoformat(), 'time': at, 'pet_name': 'Mini', 'service_type': service,
            'symptoms': 'x', 'owner_phone': '01711000077', **extra}, format='json')

    def free(self, kind, minutes=None):
        return [s['time'] for s in get_slots(self.day, kind=kind, minutes=minutes) if s['is_available']]

    def test_surgery_blocks_time_for_its_whole_length(self):
        done = self.book('16:00')
        self.assertEqual(done.status_code, 201, done.data)
        self.assertEqual((done.data['kind'], done.data['duration_minutes']), ('SURGERY', 90))
        self.assertEqual(self.free('VISIT')[0], '17:40')  # 17:20 would start before the surgery ends
        self.assertEqual(self.book('15:00').status_code, 400)
        self.assertEqual(self.book('17:20', 'General Health Checkup').status_code, 400)
        self.assertEqual(self.book('17:40', 'General Health Checkup').status_code, 201)
        self.assertEqual(self.book('14:30').status_code, 201)  # ends exactly when the other starts

    def test_visits_block_surgery_and_two_visits_do_not_count_as_overlap(self):
        self.assertEqual(self.book('16:20', 'General Health Checkup').status_code, 201)
        self.assertEqual(self.book('16:40', 'General Health Checkup').status_code, 201)
        self.assertNotIn('16:00', self.free('SURGERY', 90))
        self.assertIn('14:30', self.free('SURGERY', 90))
        DoctorSchedule.objects.filter(kind='SURGERY').update(max_patients_per_slot=2)
        self.assertEqual(self.book('10:00').status_code, 201)
        self.assertEqual(self.book('11:30').status_code, 201)
        self.assertEqual(self.book('10:30').status_code, 201)  # at any moment only two are running
        self.assertEqual(self.book('10:30').status_code, 400)

    def test_times_follow_the_chosen_service(self):
        def times(service):
            return self.api.get('/api/v1/slots/', {'date': self.day.isoformat(), 'service': service}).data['slots']
        self.assertEqual(times(self.SURGERY)[-1]['time'], '16:30')
        self.assertEqual(times('General Health Checkup')[0]['time'], '16:00')
        self.assertEqual(times('Fracture and bone surgery')[-1]['time'], '15:00')

    def test_nobody_pays_for_a_surgery_without_a_price(self):
        done = self.book('10:00', payment_method='BKASH', transaction_id='')
        self.assertEqual((done.status_code, done.data['payment_method']), (201, 'COD'))
        self.sign_in(self.staff)
        self.assertEqual(self.api.get('/api/v1/staff/payments/?status=collect').data['results'], [])

    def test_moving_a_surgery_keeps_its_length_and_ignores_itself(self):
        self.sign_in(self.user)
        ref = self.book('10:00').data['booking_id']
        found = self.api.get('/api/v1/slots/', {'date': self.day.isoformat(), 'visit': ref}).data['slots']
        self.assertTrue(next(s for s in found if s['time'] == '10:30')['is_available'])
        moved = self.api.post(f'/api/v1/me/appointments/{ref}/reschedule/', {
            'date': self.day.isoformat(), 'time': '10:30'}, format='json')
        self.assertEqual((moved.status_code, moved.data['duration_minutes']), (200, 90))

    def test_a_booking_needs_a_phone_number_or_an_email(self):
        for phone, words in (('', 'phone number or email'), ('12', '11 digits')):
            self.assertIn(words, self.book('12:00', owner_phone=phone).data['message'])
        self.assertFalse(Appointment.objects.exists())
        # With an account the clinic already has one of the two.
        mail_only = CustomUser.objects.create_user(email='only@example.com', password='x')
        self.sign_in(mail_only)
        self.assertEqual(self.book('14:00', owner_phone='').data['owner_email'], 'only@example.com')
        self.api.force_authenticate(None)
        self.api.credentials()
        ClinicInfo.objects.update(contact_required=False)
        self.assertEqual(self.book('10:00', owner_phone='').status_code, 201)
        ClinicInfo.objects.update(contact_required=True)
        done = self.book('12:00', owner_phone='', owner_email='rima@mail.com', owner_address='Kazihata')
        self.assertEqual(done.status_code, 201)
        found = self.api.post('/api/v1/track/', {'reference': done.data['booking_id'], 'phone': 'Rima@mail.com'}, format='json')
        self.assertEqual(found.status_code, 200)
        empty = Appointment.objects.filter(owner_phone='').first()
        for contact in ('', ' '):
            self.assertNotEqual(self.api.post('/api/v1/track/', {
                'reference': empty.booking_id, 'phone': contact}, format='json').status_code, 200)

    def test_staff_control_what_can_be_booked(self):
        self.sign_in(self.staff)
        made = self.api.post('/api/v1/staff/services/', {'name': 'Grooming', 'name_bn': 'গ্রুমিং', 'fee': '300', 'minutes': 40}, format='json')
        self.assertEqual(made.status_code, 201, made.data)
        done = self.book('16:00', 'Grooming')
        self.assertEqual((done.data['consultation_fee'], done.data['duration_minutes']), ('300.00', 40))
        self.assertEqual(self.api.patch('/api/v1/staff/clinic/', {'surgery_booking_open': False}, format='json').status_code, 200)
        self.assertEqual(self.book('10:00').status_code, 400)
        self.assertEqual({s['kind'] for s in self.api.get('/api/v1/bootstrap/').data['services']}, {'VISIT'})
        self.api.patch('/api/v1/staff/clinic/', {'booking_open': False}, format='json')
        self.assertEqual(self.api.get('/api/v1/bootstrap/').data['next_slot'], None)
        self.assertContains(self.client.get('/appointments/book/'), 'paused')

    def test_web_booking_pages(self):
        self.assertContains(self.client.get('/appointments/book/?kind=surgery'), 'Fracture and bone surgery')
        self.assertContains(self.client.get('/appointments/book/?service=Dental'), 'Dental &amp; Oral Hygiene')
        page = self.client.post('/appointments/book/', {
            'appointment_date': self.day.isoformat(), 'appointment_time': '10:00', 'pet_name': 'P',
            'service_type': self.SURGERY, 'symptoms': 's', 'owner_phone': '01711000077'}, follow=True)
        self.assertContains(page, 'Surgery requested')
        self.client.logout()
        ref = Appointment.objects.get().booking_id
        self.assertEqual(self.client.get(f'/appointments/confirmation/{ref}/').status_code, 404)


class CommunityTests(Base):
    DATA = {'pet_name': 'Mini', 'pet_species': 'Cat', 'problem': 'Fever', 'story': 'Better in two days',
            'helped': 5, 'treatment': 4, 'service': 5}

    def test_a_review_waits_for_the_clinic_then_everyone_sees_it(self):
        self.assertEqual(self.api.post('/api/v1/community/', self.DATA).status_code, 401)
        self.sign_in(self.user)
        made = self.api.post('/api/v1/community/', {**self.DATA, 'photo': photo(), 'status': 'APPROVED'})
        self.assertEqual((made.status_code, made.data['status']), (201, 'PENDING'), made.data)
        self.assertEqual(len(self.api.get('/api/v1/community/').data['mine']), 1)
        self.api.credentials()
        self.assertEqual(self.api.get('/api/v1/community/').data['reviews'], [])
        self.assertNotContains(self.client.get('/community/'), 'Better in two days')
        self.sign_in(self.staff)
        url = f"/api/v1/staff/reviews/{made.data['id']}/"
        self.assertEqual(self.api.get('/api/v1/staff/summary/').data['reviews_pending'], 1)
        self.api.patch(url, {'status': 'APPROVED', 'reply': 'Thank you', 'story': 'changed', 'helped': 1}, format='json')
        self.api.credentials()
        shown = self.api.get('/api/v1/community/').data
        self.assertEqual((shown['reviews'][0]['story'], shown['reviews'][0]['helped']), ('Better in two days', 5))
        self.assertEqual(shown['summary']['treatment'], 4)
        self.assertContains(self.client.get('/community/'), 'Thank you')
        self.assertContains(self.client.get('/'), 'Better in two days')
        Review.objects.get().photo.delete()

    def test_reviews_never_show_contact_details(self):
        self.user.last_name = 'Akter'
        self.user.first_name = 'Rima'
        self.user.save()
        Review.objects.create(user=self.user, status='APPROVED', **self.DATA)
        text = str(self.api.get('/api/v1/community/').data) + self.client.get('/community/').content.decode()
        self.assertIn('Rima A.', text)
        for private in ('rima@example.com', '01711000001', 'Akter'):
            self.assertNotIn(private, text)

    def test_a_review_opens_in_full_with_its_stars(self):
        review = Review.objects.create(user=self.user, status='APPROVED', reply='Glad to hear it', **self.DATA)
        for path in ('/', '/community/'):
            page = self.client.get(path)
            self.assertContains(page, f'data-review="{review.pk}"', count=1)
            full = page.content.decode().split(f'<template id="review-{review.pk}">')[1].split('</template>')[0]
            for part in ('Better in two days', 'Glad to hear it', 'How much it helped', 'aria-label="5 / 5"', 'aria-label="4 / 5"'):
                self.assertIn(part, full)
        latest = self.api.get('/api/v1/bootstrap/').data['community']['latest']
        self.assertEqual([(r['id'], r['story'], r['treatment']) for r in latest], [(review.pk, 'Better in two days', 4)])

    def test_bad_reviews_and_likes(self):
        self.sign_in(self.user)
        for bad in ({'helped': 9}, {'helped': ''}, {'problem': ''}, {'pet_name': ''}):
            self.assertEqual(self.api.post('/api/v1/community/', {**self.DATA, **bad}, format='json').status_code, 400, bad)
        review = Review.objects.create(user=self.staff, status='APPROVED', **self.DATA)
        url = f'/api/v1/community/{review.pk}/like/'
        self.assertEqual(self.api.post(url).data, {'liked': True, 'like_count': 1})
        self.assertTrue(self.api.get('/api/v1/community/').data['reviews'][0]['liked'])
        self.assertEqual(self.api.post(url).data, {'liked': False, 'like_count': 0})
        self.assertEqual(self.api.delete(f'/api/v1/community/{review.pk}/').status_code, 404)
        self.client.force_login(self.user)
        self.assertEqual(self.client.post(f'/community/{review.pk}/like/').json(), {'liked': True, 'count': 1})
        self.client.post('/community/', {**self.DATA, 'problem': 'From the website'})
        self.assertTrue(Review.objects.filter(problem='From the website', status='PENDING').exists())


class ClinicWorkTests(Base):
    def patient(self, **extra):
        return self.api.post('/api/v1/staff/appointments/', {
            'service_type': 'General Health Checkup', 'pet_name': 'Tom', 'pet_species': 'Cat', 'diagnosis': 'fever',
            'fee': '500', 'payment_status': 'PAID', **extra}, format='json')

    def setUp(self):
        super().setUp()
        self.sign_in(self.staff)

    def test_walk_in_patients_are_counted_with_online_ones(self):
        self.assertEqual(self.patient().status_code, 201)
        self.patient(diagnosis='FEVER', pet_species='Dog')
        surgery = self.patient(service_type='Fracture and bone surgery', diagnosis='Fracture', fee='6000')
        self.assertEqual((surgery.data['kind'], surgery.data['duration_minutes']), ('SURGERY', 180))
        self.patient(status='CANCELLED', diagnosis='Mange')
        month = local_now().strftime('%Y-%m')
        data = self.api.get(f'/api/v1/staff/results/?month={month}').data
        self.assertEqual((data['patients'], data['surgery_count'], data['money'], data['at_clinic']), (3, 1, 7500, 3))
        self.assertEqual(data['diseases'][0], {'name': 'Fever', 'label': 'Fever', 'count': 2})
        self.assertEqual(data['surgeries'][0]['name'], 'Fracture and bone surgery')
        self.assertEqual({g['name'] for g in data['diseases_by_pet']}, {'Cat', 'Dog'})
        self.assertEqual(len(data['months']), 12)
        self.assertEqual(self.api.get('/api/v1/staff/results/?month=1999-01').data['month'], '')

    def test_results_are_private_until_staff_share_them_and_then_have_no_names(self):
        self.assertEqual((self.api.get('/api/v1/results/').status_code, self.client.get('/results/').status_code), (404, 404))
        ClinicInfo.objects.update(show_results=True)
        self.patient(owner_name='Secret Person', owner_phone='01799999999')
        self.api.credentials()
        shown = self.api.get('/api/v1/results/').data
        self.assertEqual(shown['patients'], 1)
        self.assertNotIn('money', shown)
        self.assertNotIn('money', shown['months'][-1])
        page = self.client.get('/results/')
        for private in ('Secret', '0179', 'Money', '৳'):
            self.assertNotContains(page, private)
        self.assertEqual(self.api.get('/api/v1/staff/results/').status_code, 401)
        ClinicInfo.objects.update(show_results=False)
        self.assertEqual((self.api.get('/api/v1/results/').status_code, self.client.get('/results/').status_code), (404, 404))

    def test_counter_sale_takes_the_same_stock(self):
        Product.objects.filter(pk=self.toy.pk).update(stock_quantity=21)
        done = self.api.post('/api/v1/staff/orders/counter/', {
            'items': [{'product_id': self.toy.id, 'quantity': 2}], 'discount': 60}, format='json')
        self.assertEqual((done.status_code, done.data['total_amount'], done.data['payment_status']), (201, '1500.00', 'PAID'))
        in_app = next(p for p in self.api.get('/api/v1/bootstrap/').data['products'] if p['id'] == self.toy.id)
        self.assertEqual(in_app['stock_quantity'], 19)
        self.assertContains(self.client.get(f'/shop/product/{self.toy.slug}/'), '19 in stock')
        self.assertEqual(self.client.get(f'/shop/api/stock/?ids={self.toy.id}').json(), {str(self.toy.id): 19})
        self.assertEqual(self.order([{'product_id': self.toy.id, 'quantity': 19}]).status_code, 201)
        self.assertContains(self.client.get(f'/shop/product/{self.toy.slug}/'), 'Out of stock')
        self.assertContains(self.client.get('/shop/'), 'Out of stock')
        sold_out = Product.objects.filter(is_active=True, stock_quantity=0)
        self.assertIn(self.toy, sold_out)
        self.assertEqual(self.api.get('/api/v1/staff/summary/').data['out_of_stock'], sold_out.count())
        for items in ([{'product_id': self.toy.id, 'quantity': 1}], [], [{'product_id': self.food.id, 'quantity': -1}]):
            self.assertEqual(self.api.post('/api/v1/staff/orders/counter/', {'items': items}, format='json').status_code, 400)
        best = self.api.get('/api/v1/staff/results/').data['products'][0]
        self.assertEqual((best['name'], best['count']), (self.toy.name, 21))

    def test_editing_a_product_does_not_undo_a_sale(self):
        url = f'/api/v1/staff/products/{self.toy.id}/'  # stock 4
        self.order([{'product_id': self.toy.id, 'quantity': 2}])
        saved = self.api.patch(url, {'name': 'Toy', 'stock_quantity': 4, 'stock_seen': 4}, format='json')
        self.assertEqual(saved.data['stock_quantity'], 2)
        saved = self.api.patch(url, {'stock_quantity': 12, 'stock_seen': 2}, format='json')
        self.assertEqual(saved.data['stock_quantity'], 12)
        self.client.force_login(self.staff)
        form = self.client.get(f'/admin/products/{self.toy.id}/').context['form']
        data = {k: v for k, v in form.initial.items() if v is not None and k != 'image'}
        self.order([{'product_id': self.toy.id, 'quantity': 3}])
        self.client.post(f'/admin/products/{self.toy.id}/', {**data, 'stock_seen': 12, 'stock_quantity': 12})
        self.toy.refresh_from_db()
        self.assertEqual(self.toy.stock_quantity, 9)

    def test_staff_can_set_any_time_and_are_warned_about_overlap(self):
        day = (local_now().date() + timedelta(days=2)).isoformat()
        first = self.patient(service_type='Other surgery', date=day, time='23:00', status='CONFIRMED')
        self.assertEqual((first.status_code, first.data['warning']), (201, ''))
        second = self.patient(date=day, time='23:30', status='CONFIRMED')
        self.assertIn(first.data['booking_id'], second.data['warning'])
        changed = self.api.post(f"/api/v1/staff/appointments/{first.data['id']}/manage/", {
            'duration_minutes': 30, 'fee': '8000', 'diagnosis': 'Tumour'}, format='json')
        self.assertEqual((changed.data['duration_minutes'], changed.data['consultation_fee'], changed.data['warning']), (30, '8000.00', ''))
        for bad in ({'date': 'x'}, {'time': '99:99'}, {'fee': 'abc'}, {'service_type': ''}, {'duration_minutes': 'x'}):
            self.assertEqual(self.patient(**bad).status_code, 400, bad)

    def test_panel_pages_and_walk_in_form(self):
        self.client.force_login(self.staff)
        saved = self.client.post('/admin/visits/new/', {
            'service_type': 'Other surgery', 'date': local_now().date().isoformat(), 'time': '11:00', 'pet_name': '',
            'pet_species': 'Bird', 'diagnosis': 'Wound', 'fee': '900', 'status': 'COMPLETED', 'payment_status': 'PAID'})
        visit = Appointment.objects.get()
        self.assertRedirects(saved, f'/admin/visits/{visit.pk}/')
        self.assertEqual((visit.kind, visit.source, visit.payment_status), ('SURGERY', 'CLINIC', 'PAID'))
        Review.objects.create(user=self.user, status='PENDING', **CommunityTests.DATA)
        for page in ('results/', 'booking/', 'sale/', 'visits/new/', 'services/', 'services/new/', 'reviews/',
                     f'reviews/{Review.objects.get().pk}/', 'case-categories/new/', 'visits/?scope=surgery',
                     'visits/?scope=nodisease', '', f'services/{Service.objects.first().pk}/'):
            self.assertEqual(self.client.get(f'/admin/{page}').status_code, 200, page)
        self.assertEqual(self.client.get('/admin/reviews/new/').status_code, 404)
        done = self.client.post('/admin/sale/', {f'qty_{self.toy.id}': '1', 'discount': ''})
        self.assertRedirects(done, f'/admin/orders/{Order.objects.get().pk}/')
        sent = as_sent(self.client.get('/admin/booking/')) | {'booking_days_ahead': 30, 'surgery_booking_open': 'on'}
        sent.pop('booking_open')
        self.client.post('/admin/booking/', sent)
        clinic = ClinicInfo.current()
        self.assertEqual((clinic.booking_days_ahead, clinic.booking_open, clinic.surgery_booking_open), (30, False, True))
        self.client.force_login(self.user)
        for page in ('results/', 'booking/', 'sale/', 'visits/new/', 'reviews/'):
            self.assertEqual(self.client.get(f'/admin/{page}').status_code, 403, page)


class ProfileTests(Base):
    def test_photo_and_history(self):
        self.sign_in(self.user)
        self.assertEqual(self.api.patch('/api/v1/me/', {'avatar': photo('x.html')}).status_code, 200)
        self.user.refresh_from_db()
        self.assertTrue(self.user.avatar.name.endswith('.png'))
        self.assertIn('/avatars/', self.api.get('/api/v1/me/').data['avatar'])
        self.user.avatar.delete()
        Appointment.objects.create(
            user=self.user, pet_name='M', service_type='Other surgery', kind='SURGERY', symptoms='x', status='COMPLETED',
            appointment_date=timezone.localdate(), appointment_time=time(11), consultation_fee=900, payment_status='PAID')
        self.order([{'product_id': self.toy.id, 'quantity': 2}])
        history = self.api.get('/api/v1/me/').data['history']
        self.assertEqual((history['surgeries'], history['visits'], history['items'], history['paid']), (1, 0, 2, 900))
        self.client.force_login(self.user)
        self.client.post('/accounts/dashboard/', {'change_photo': 1, 'avatar': photo()})
        self.user.refresh_from_db()
        self.assertTrue(self.user.avatar)
        self.user.avatar.delete()

    def test_pages_in_bangla(self):
        self.client.cookies['django_language'] = 'bn'
        for page, word in (('/', 'কমিউনিটি'), ('/appointments/book/', 'সার্জারি'), ('/accounts/login/', 'মনে রাখুন'), ('/news/', 'অফার')):
            self.assertContains(self.client.get(page), word)


class SpeedTests(Base):
    """Each question to the database is a trip to Supabase, so the first pages must not ask many."""

    def test_first_pages_ask_few_questions(self):
        for path, most in (('/', 15), ('/appointments/book/', 10)):
            with CaptureQueriesContext(connection) as asked:
                self.assertEqual(self.client.get(path).status_code, 200)
            self.assertLessEqual(len(asked), most, path)

    def test_a_change_to_the_clinic_shows_on_the_next_page(self):
        self.client.get('/')
        clinic = ClinicInfo.current()
        clinic.doctor_name = 'Dr. Changed'
        clinic.save()
        self.assertContains(self.client.get('/?lang=en'), 'Dr. Changed')


class AwakeTests(TestCase):
    """The site stays awake in the daytime, and nobody has to look at the black page of the host."""

    def test_awake_only_in_its_hours_and_only_at_render(self):
        import datetime as dt
        import os
        from unittest import mock
        from core import awake
        at = lambda hour: dt.datetime(2027, 1, 2, hour, 30)
        with mock.patch.dict(os.environ):
            for name in ('AWAKE_HOURS', 'RENDER_EXTERNAL_URL'):
                os.environ.pop(name, None)
            self.assertEqual([awake.is_open(at(hour)) for hour in (0, 6, 7, 15, 23)], [False, False, True, True, True])
            self.assertIsNone(awake.start())  # on the computer of the clinic nothing starts
            os.environ['RENDER_EXTERNAL_URL'] = 'https://clinic.example'
            for wrong in ('', 'always', '9-5', '7-30'):
                os.environ['AWAKE_HOURS'] = wrong
                self.assertFalse(awake.is_open(at(12)))
                self.assertIsNone(awake.start())

    def test_one_round_visits_the_public_address(self):
        from unittest import mock
        from core import awake
        with mock.patch.object(awake.time, 'sleep', side_effect=[None, None, KeyboardInterrupt]), \
                mock.patch.object(awake, 'is_open', side_effect=[True, False]), mock.patch.object(awake.urllib.request, 'urlopen', side_effect=OSError) as web:
            with self.assertRaises(KeyboardInterrupt), self.assertLogs('core.awake', 'WARNING'):
                awake._stay('https://clinic.example')
        web.assert_called_once()
        self.assertEqual(web.call_args[0][0], 'https://clinic.example/health/')

    def test_every_page_says_it_is_ours(self):
        for path in ('/', '/health/', '/accounts/login/', '/no-such-page/', '/manage/'):
            self.assertEqual(self.client.get(path)['X-Clinic'], '1', path)
        self.assertContains(self.client.get('/sw.js'), '/static/opening.html')

    def test_the_new_number_replaces_the_old_one(self):
        from importlib import import_module
        from django.apps import apps
        from core.models import ClinicInfo, NoticeOffer
        from shop.models import PaymentMethod
        clinic = ClinicInfo.current()
        clinic.cell_number, clinic.emergency_contact = '+8801316254500', '01711000001'
        clinic.save()
        notice = NoticeOffer.objects.create(title='Call', content='call +8801316254500 now', bangla={'content': '01316254500 নম্বরে'})
        bkash, _ = PaymentMethod.objects.update_or_create(code='BKASH', defaults={'name': 'bKash', 'account_number': '01316254500'})
        import_module('core.migrations.0016_new_phone_number').new_number(apps, None)
        for item in (clinic, notice, bkash):
            item.refresh_from_db()
        self.assertEqual((clinic.cell_number, clinic.emergency_contact), ('+8801338848565', '01711000001'))
        self.assertEqual((notice.content, notice.bangla['content']), ('call +8801338848565 now', '01338848565 নম্বরে'))
        self.assertEqual(bkash.account_number, '01338848565')
