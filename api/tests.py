import io
import json
from datetime import time, timedelta
from decimal import Decimal

from django.conf import settings
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import connection
from django.test import SimpleTestCase, TestCase
from django.utils import timezone
from PIL import Image
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

import setup_supabase
from accounts.models import CustomUser
from appointments.models import Appointment, ClosedDate, DoctorSchedule
from appointments.services import get_slots, local_now
from core.models import ClinicInfo, NoticeOffer
from core.youtube import youtube_id
from news.models import NewsPost
from shop.models import Category, Order, Product


def photo(name='p.png', content=None):
    data = io.BytesIO()
    Image.new('RGB', (4, 4), 'green').save(data, 'PNG')
    return SimpleUploadedFile(name, content or data.getvalue(), 'image/png')


class Base(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command('seed_data', stdout=io.StringIO())
        cls.staff = CustomUser.objects.get(email='professorsvetandpetcare@gmail.com')
        cls.user = CustomUser.objects.create_user(email='rima@example.com', phone='01711000001', password='pass-Rima-77')
        cls.food = Product.objects.get(sku='RC-MAXI-4K')      # 4200, on sale for 3850, stock 18
        cls.toy = Product.objects.get(sku='TOY-LSR-AUTO')     # 890, on sale for 780, stock 4
        cls.rx = Product.objects.get(sku='MED-CFP-200')

    def setUp(self):
        cache.clear()
        self.api = APIClient()

    def sign_in(self, user):
        token, _ = Token.objects.get_or_create(user=user)
        self.api.credentials(HTTP_AUTHORIZATION=f'Token {token.key}')

    def order(self, items=None, **extra):
        data = {'items': items or [{'product_id': self.toy.id, 'quantity': 1}], 'full_name': 'Rima',
                'phone': '01711000001', 'shipping_address': 'Kazihata', 'payment_method': 'COD', **extra}
        return self.api.post('/api/v1/orders/', data, format='json')

    def next_open_day(self):
        day = local_now().date() + timedelta(days=1)
        return day


class YoutubeTests(TestCase):
    def test_link_forms(self):
        for url in ('https://youtu.be/dQw4w9WgXcQ?si=abc', 'https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=3',
                    'https://m.youtube.com/shorts/dQw4w9WgXcQ', 'youtube.com/live/dQw4w9WgXcQ?feature=share'):
            self.assertEqual(youtube_id(url), 'dQw4w9WgXcQ', url)
        for url in ('https://evil.com/watch?v=dQw4w9WgXcQ', 'https://youtube.com.evil.com/watch?v=dQw4w9WgXcQ',
                    'javascript:alert(1)', ''):
            self.assertEqual(youtube_id(url), '', url)


class OfferTests(Base):
    def offer(self, **kw):
        now = timezone.now()
        products = kw.pop('products', [])
        offer = NoticeOffer.objects.create(**{
            'title': 'Eid', 'content': 'x', 'start_date': now - timedelta(days=1),
            'end_date': now + timedelta(days=1), **kw})
        offer.products.set(products)
        return offer

    def price(self, product):
        return Product.objects.get(pk=product.pk).current_price

    def test_offer_changes_price_only_inside_its_dates(self):
        offer = self.offer(offer_price=500, products=[self.toy])
        self.assertEqual(self.price(self.toy), 500)
        self.assertEqual(self.price(self.food), 3850)
        offer.end_date = timezone.now() - timedelta(minutes=1)
        offer.save()
        self.assertEqual(self.price(self.toy), 780)
        offer.start_date, offer.end_date = timezone.now() + timedelta(hours=1), None
        offer.save()
        self.assertEqual(self.price(self.toy), 780)

    def test_category_percentage_and_lowest_price_wins(self):
        self.offer(discount_percentage=50, category=self.food.category)
        self.offer(discount_percentage=5, products=[self.food])
        self.assertEqual(self.price(self.food), 2100)

    def test_coupon_applies_only_to_its_category(self):
        items = [{'product_id': self.food.id, 'quantity': 1}, {'product_id': self.toy.id, 'quantity': 1}]
        data = self.api.post('/api/v1/quote/', {'items': items, 'coupon_code': 'petfood15'}, format='json').data
        self.assertEqual(data['discount'], Decimal('577.50'))
        self.assertEqual(data['total'], Decimal('4630') - Decimal('577.50') + 60)
        only_toy = self.api.post('/api/v1/quote/', {'items': items[1:], 'coupon_code': 'PETFOOD15'}, format='json').data
        self.assertIn('does not apply', only_toy['coupon_error'])

    def test_ended_coupon_is_refused(self):
        NoticeOffer.objects.filter(discount_code='PETFOOD15').update(end_date=timezone.now() - timedelta(days=1))
        data = self.api.post('/api/v1/quote/', {
            'items': [{'product_id': self.food.id, 'quantity': 1}], 'coupon_code': 'PETFOOD15'}, format='json').data
        self.assertTrue(data['coupon_error'])
        self.assertEqual(data['discount'], 0)


class OrderTests(Base):
    def test_order_uses_server_prices_and_takes_stock(self):
        result = self.order([{'product_id': self.toy.id, 'quantity': 2, 'price': 1}])
        self.assertEqual(result.status_code, 201, result.data)
        self.assertEqual(Decimal(result.data['total_amount']), 780 * 2 + 60)
        self.toy.refresh_from_db()
        self.assertEqual(self.toy.stock_quantity, 2)

    def test_cannot_oversell_or_use_negative_quantity(self):
        for quantity in (5, 0, -3):
            self.assertEqual(self.order([{'product_id': self.toy.id, 'quantity': quantity}]).status_code, 400)
        self.assertEqual(Order.objects.count(), 0)

    def test_changed_total_is_not_charged_silently(self):
        result = self.order(expected_total='1')
        self.assertEqual(result.status_code, 400)
        self.assertIn('Prices changed', result.data['message'])

    def test_typed_transaction_id_is_never_paid_until_staff_confirm(self):
        self.sign_in(self.user)
        first = self.order(payment_method='BKASH', transaction_id='9j4k28dm01')
        self.assertEqual(first.data['payment_status'], 'SUBMITTED')
        self.assertIn('already used', self.order(payment_method='NAGAD', transaction_id='9J4K28DM01').data['message'])
        self.assertEqual(self.order(payment_method='BKASH').status_code, 400)
        self.sign_in(self.staff)
        done = self.api.post(f"/api/v1/staff/orders/{first.data['id']}/manage/", {'payment_status': 'PAID'}, format='json')
        self.assertEqual(done.data['payment_status'], 'PAID')

    def test_prescription_is_required_and_private(self):
        items = f'[{{"product_id": {self.rx.id}, "quantity": 1}}]'
        base = {'items': items, 'full_name': 'R', 'phone': '01711000001', 'shipping_address': 'K', 'payment_method': 'COD'}
        self.assertEqual(self.api.post('/api/v1/orders/', base).status_code, 400)
        bad = self.api.post('/api/v1/orders/', {**base, 'prescription': SimpleUploadedFile('x.pdf', b'<script>')})
        self.assertEqual(bad.status_code, 400)
        good = self.api.post('/api/v1/orders/', {**base, 'prescription': photo()})
        self.assertEqual(good.status_code, 201, good.data)
        order = Order.objects.get()
        url = f'/admin/orders/{order.pk}/prescription/'
        self.assertEqual(self.client.get(url).status_code, 302)
        self.assertEqual(self.client.get(f'/media/{order.prescription_file.name}').status_code, 404)
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.client.force_login(self.staff)
        self.assertEqual(b''.join(self.client.get(url).streaming_content)[:4], b'\x89PNG')
        order.prescription_file.delete()

    def test_cancelling_returns_stock_once(self):
        order = self.order([{'product_id': self.toy.id, 'quantity': 3}]).data
        self.sign_in(self.staff)
        url = f"/api/v1/staff/orders/{order['id']}/manage/"
        self.api.post(url, {'status': 'CANCELLED'}, format='json')
        self.api.post(url, {'status': 'CANCELLED'}, format='json')
        self.assertEqual(self.api.post(url, {'status': 'CONFIRMED'}, format='json').status_code, 400)
        self.toy.refresh_from_db()
        self.assertEqual(self.toy.stock_quantity, 4)

    def test_guest_tracking_needs_matching_phone(self):
        number = self.order().data['order_number']
        wrong = self.api.post('/api/v1/track/', {'reference': number, 'phone': '01700000000'}, format='json')
        right = self.api.post('/api/v1/track/', {'reference': number, 'phone': '+8801711000001'}, format='json')
        self.assertEqual((wrong.status_code, right.status_code), (404, 200))


class BookingTests(Base):
    def book(self, day, at='17:00', **extra):
        return self.api.post('/api/v1/appointments/', {
            'date': day.isoformat(), 'time': at, 'owner_name': 'Rima', 'owner_phone': '01711000001', 'pet_name': 'Mini',
            'pet_species': 'Cat', 'service_type': 'General Health Checkup', 'symptoms': 'Fever', **extra}, format='json')

    def test_slot_is_taken_once_and_capacity_is_respected(self):
        day = self.next_open_day()
        self.assertEqual(self.book(day).status_code, 201)
        self.assertIn('just taken', self.book(day).data['message'])
        DoctorSchedule.objects.filter(day_of_week=day.weekday()).update(max_patients_per_slot=2)
        self.assertEqual(self.book(day).status_code, 201)

    def test_invalid_times_and_closed_days(self):
        day = self.next_open_day()
        self.assertEqual(self.book(day, '03:00').status_code, 400)
        self.assertEqual(self.book(day - timedelta(days=2)).status_code, 400)
        ClosedDate.objects.create(date=day, reason='Eid holiday')
        self.assertEqual(get_slots(day), [])
        self.assertEqual(self.book(day).data['message'], 'Eid holiday')

    def test_owner_can_move_and_cancel_but_others_cannot(self):
        self.sign_in(self.user)
        day = self.next_open_day()
        ref = self.book(day).data['booking_id']
        moved = self.api.post(f'/api/v1/me/appointments/{ref}/reschedule/', {
            'date': day.isoformat(), 'time': '17:20'}, format='json')
        self.assertEqual(moved.data['appointment_time'], '17:20')
        self.sign_in(self.staff)
        self.assertEqual(self.api.post(f'/api/v1/me/appointments/{ref}/cancel/').status_code, 404)
        self.sign_in(self.user)
        self.assertEqual(self.api.post(f'/api/v1/me/appointments/{ref}/cancel/').data['status'], 'CANCELLED')
        self.assertEqual(self.book(day, '17:20').status_code, 201)


class StaffTests(Base):
    def test_customers_and_guests_are_kept_out(self):
        for user in (None, self.user):
            if user:
                self.sign_in(user)
                self.client.force_login(user)
            for path in ('summary/', 'products/', 'orders/', 'appointments/', 'clinic/'):
                self.assertIn(self.api.get(f'/api/v1/staff/{path}').status_code, (401, 403), path)
            self.assertIn(self.client.get('/admin/').status_code, (302, 403))
            self.assertIn(self.client.get('/admin/products/new/').status_code, (302, 403))

    def test_product_added_in_app_shows_on_website_and_app(self):
        self.sign_in(self.staff)
        made = self.api.post('/api/v1/staff/products/', {
            'name': 'স্মার্ট ফিডার', 'category': Category.objects.get(slug='gadgets').id, 'price': '2500',
            'short_description': 'Feeds on time', 'description': 'Details', 'stock_quantity': 3}, format='json')
        self.assertEqual(made.status_code, 201, made.data)
        pic = self.api.patch(f"/api/v1/staff/products/{made.data['id']}/", {'image': photo()})
        self.assertEqual(pic.status_code, 200, pic.data)
        self.assertContains(self.client.get('/shop/?category=gadgets'), 'স্মার্ট ফিডার')
        names = [p['name'] for p in APIClient().get('/api/v1/bootstrap/').data['products']]
        self.assertIn('স্মার্ট ফিডার', names)
        Product.objects.get(pk=made.data['id']).image.delete()

    def test_offer_and_news_added_on_website_show_in_app(self):
        self.client.force_login(self.staff)
        now = timezone.localtime()
        made = self.client.post('/admin/offers/new/', {
            'title': 'Toy week', 'content': 'All week', 'badge_type': 'OFFER', 'badge_text': 'Sale',
            'offer_price': '600', 'products': [self.toy.id], 'min_order_amount': 0, 'priority': 1,
            'is_active': 'on', 'is_banner': 'on',
            'start_date': (now - timedelta(hours=1)).strftime('%Y-%m-%dT%H:%M'),
            'end_date': (now + timedelta(days=7)).strftime('%Y-%m-%dT%H:%M')})
        self.assertRedirects(made, '/admin/offers/')
        self.client.post('/admin/news/new/', {
            'title': 'Vaccine day', 'kind': 'VIDEO', 'summary': 'Watch', 'is_published': 'on',
            'video_url': 'https://youtu.be/dQw4w9WgXcQ', 'published_at': (now - timedelta(minutes=5)).strftime('%Y-%m-%dT%H:%M')})
        data = APIClient().get('/api/v1/bootstrap/').data
        toy = next(p for p in data['products'] if p['id'] == self.toy.id)
        self.assertEqual(Decimal(toy['current_price']), 600)
        self.assertIn('Toy week', [o['title'] for o in data['offers']])
        self.assertEqual(data['news'][0]['youtube_id'], 'dQw4w9WgXcQ')
        self.assertContains(self.client.get(f"/news/{data['news'][0]['id']}/"), 'youtube-nocookie.com/embed/dQw4w9WgXcQ')

    def test_bad_offers_are_refused_by_the_api(self):
        self.sign_in(self.staff)
        base = {'title': 'T', 'content': 'c'}
        for bad in ({'discount_percentage': 10, 'offer_price': 5}, {'discount_code': 'VACCINE10', 'discount_percentage': 5},
                    {'start_date': '2027-02-02T00:00', 'end_date': '2027-02-01T00:00'}, {'video_url': 'https://vimeo.com/1'}):
            self.assertEqual(self.api.post('/api/v1/staff/offers/', {**base, **bad}, format='json').status_code, 400, bad)
        method = self.api.get('/api/v1/staff/payment-methods/').data[3]
        self.assertEqual(self.api.patch(
            f"/api/v1/staff/payment-methods/{method['id']}/", {'is_active': True}, format='json').status_code, 400)

    def test_scheduled_and_hidden_news_stay_private(self):
        NewsPost.objects.create(title='Later', summary='s', published_at=timezone.now() + timedelta(days=1))
        NewsPost.objects.create(title='Hidden', summary='s', is_published=False)
        self.assertEqual(APIClient().get('/api/v1/bootstrap/').data['news'], [])

    def test_seed_never_overwrites_staff_edits(self):
        ClinicInfo.objects.update(cell_number='0170')
        self.rx.delete()
        call_command('seed_data', stdout=io.StringIO())
        self.assertEqual(ClinicInfo.current().cell_number, '0170')
        self.assertFalse(Product.objects.filter(sku='MED-CFP-200').exists())

    def test_every_panel_page_opens(self):
        self.client.force_login(self.staff)
        self.order()
        visit = Appointment.objects.create(
            owner_name='A', owner_phone='1', pet_name='P', service_type='General Health Checkup', symptoms='s',
            appointment_date=local_now().date(), appointment_time=time(17))
        sections = ['products', 'categories', 'offers', 'news', 'cases', 'payment-methods', 'customers']
        pages = ['', 'clinic/', 'orders/', 'visits/', f'orders/{Order.objects.get().pk}/', f'visits/{visit.pk}/',
                 'accounts/', 'accounts/?add=cost', 'booking/', 'services/', f'customers/{self.user.pk}/', f'products/{self.toy.pk}/',
                 *[f'{s}/' for s in sections], *[f'{s}/new/' for s in sections if s != 'customers']]
        for page in pages:
            self.assertEqual(self.client.get(f'/admin/{page}').status_code, 200, page)


class AccountTests(Base):
    def test_register_login_and_password_change(self):
        made = self.api.post('/api/v1/auth/register/', {
            'full_name': 'Karim Ali', 'email': 'rima@other.com', 'phone': '01811000002', 'password': 'karim-Pass-9'}, format='json')
        self.assertEqual(made.status_code, 201, made.data)
        self.assertFalse(made.data['user']['is_staff'])
        login = self.api.post('/api/v1/auth/login/', {'credential': '+8801811000002', 'password': 'karim-Pass-9'}, format='json')
        self.assertEqual(login.status_code, 200)
        self.api.credentials(HTTP_AUTHORIZATION=f"Token {login.data['token']}")
        self.api.patch('/api/v1/me/', {'is_staff': True, 'city': 'Dhaka'}, format='json')
        user = CustomUser.objects.get(email='rima@other.com')
        self.assertEqual((user.is_staff, user.city), (False, 'Dhaka'))
        changed = self.api.post('/api/v1/auth/password/', {
            'current_password': 'karim-Pass-9', 'new_password': 'another-Pass-9'}, format='json')
        self.assertEqual(changed.status_code, 200)
        self.assertEqual(self.api.get('/api/v1/me/').status_code, 401)


class AdminAccessTests(Base):
    def setUp(self):
        super().setUp()
        cache.clear()

    def test_staff_flags_alone_do_not_open_the_admin(self):
        other = CustomUser.objects.create_user(email='bhuyan@ru.ac.bd', password='Doctor-Pass-9')
        other.is_staff = other.is_superuser = True
        other.save()
        self.client.force_login(other)
        self.sign_in(other)
        self.assertEqual(self.client.get('/admin/').status_code, 403)
        self.assertEqual(self.client.get('/admin/payments/').status_code, 403)
        self.assertEqual(self.api.get('/api/v1/staff/payments/').status_code, 403)
        self.assertFalse(self.api.get('/api/v1/me/').data['is_staff'])
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get('/admin/').status_code, 200)
        self.assertRedirects(self.client.get('/manage/orders/?status=PENDING'), '/admin/orders/?status=PENDING')

    def test_the_public_pages_never_mention_the_admin(self):
        for user in (None, self.staff):
            if user:
                self.client.force_login(user)
            for path in ('/', '/shop/', '/gallery/', '/messages/', '/accounts/dashboard/', '/accounts/login/'):
                page = self.client.get(path)
                if page.status_code == 200:
                    self.assertNotContains(page, '/admin/', msg_prefix=path)
                    self.assertNotContains(page, '/manage/', msg_prefix=path)

    def test_the_admin_has_its_own_log_in(self):
        self.assertRedirects(self.client.get('/admin/orders/'), '/admin/login/?next=%2Fadmin%2Forders%2F')
        self.staff.set_password('clinic-Pass-9')
        self.staff.save()
        self.user.set_password('owner-Pass-9')
        self.user.save()
        url = '/admin/login/?next=/admin/orders/'
        wrong = self.client.post(url, {'email': self.staff.email, 'password': 'nope'})
        customer = self.client.post(url, {'email': self.user.email, 'password': 'owner-Pass-9'})
        for answer in (wrong, customer):
            self.assertContains(answer, 'Wrong email or password')
        self.assertNotIn('_auth_user_id', self.client.session)
        self.assertRedirects(self.client.post(url, {'email': self.staff.email, 'password': 'clinic-Pass-9'}), '/admin/orders/')
        self.assertRedirects(self.client.post('/admin/logout/'), '/admin/login/')
        away = self.client.post('/admin/login/?next=//evil.example/admin/', {'email': self.staff.email, 'password': 'clinic-Pass-9'})
        self.assertRedirects(away, '/admin/')

    def test_a_log_in_page_that_was_open_for_long(self):
        old = self.client_class(enforce_csrf_checks=True)
        self.assertEqual(old.post('/accounts/google/?next=/admin/', {'credential': 'x'}).url, '/admin/login/')
        self.assertContains(old.get('/admin/login/'), 'open for too long')
        self.assertRedirects(old.post('/accounts/login/', {}), '/accounts/login/')
        old.force_login(self.staff)  # in another tab
        self.assertRedirects(old.post('/accounts/google/?next=/admin/', {'credential': 'x'}), '/admin/')
        self.assertRedirects(old.post('/accounts/google/?next=//evil.example/', {'credential': 'x'}), '/accounts/dashboard/')
        old.force_login(self.user)
        self.assertRedirects(old.post('/accounts/google/?next=/admin/', {'credential': 'x'}), '/admin/login/')
        page = old.post('/appointments/book/', {'pet_name': 'Mini'}, headers={'referer': 'https://evil.example/'})
        self.assertContains(page, 'nothing was saved', status_code=403)
        self.assertNotContains(page, 'evil.example', status_code=403)
        self.assertEqual(old.post('/shop/cart/update/', '{}', content_type='application/json').json()['message'][:13], 'This page was')

    def test_language_and_theme_have_an_icon_each(self):
        page = self.client.get('/').content.decode()
        language, theme = page.index('id="pop-language"'), page.index('id="pop-theme"')
        for part in ('value="en"', 'value="bn"'):
            self.assertEqual((page.count(part), page[language:theme].count(part)), (1, 1), part)
        for part in ('data-theme="light"', 'data-theme="dark"', 'data-theme="system"'):
            self.assertEqual((page.count(part), page[theme:page.index('</header>')].count(part)), (1, 1), part)
        self.assertIn('>EN</span>', page)
        self.assertContains(self.client.get('/?lang=bn'), '>BN</span>')
        self.client.get('/?lang=en')
        self.client.force_login(self.user)
        page = self.client.get('/accounts/dashboard/')
        self.assertContains(page, 'href="/accounts/logout/"')
        self.assertContains(page, 'Visits and surgeries (0)')

    def test_every_class_has_a_style(self):
        from styles.build import ROOT, without_style
        known = set(json.loads((ROOT / 'styles' / 'no_style.json').read_text(encoding='utf-8')))
        self.assertEqual(without_style() - known, set(), 'Run: python styles/build.py')
        self.assertNotContains(self.client.get('/'), 'cdn.tailwindcss.com')

    def test_the_admin_can_be_installed(self):
        app = self.client.get('/admin/app.webmanifest').json()
        self.assertEqual((app['start_url'], app['scope'], app['display']), ('/admin/', '/admin/', 'standalone'))
        self.assertEqual({icon['sizes'] for icon in app['icons']}, {'192x192', '512x512'})
        worker = self.client.get('/admin/sw.js')
        self.assertIn('javascript', worker['Content-Type'])
        self.assertNotIn(b'OFFLINE', worker.content)

    def test_the_site_can_be_kept_as_an_app(self):
        folder = settings.BASE_DIR / 'static'
        app = json.loads((folder / 'manifest.json').read_text(encoding='utf-8'))
        self.assertEqual((app['start_url'], app['scope'], app['display']), ('/', '/', 'standalone'))
        for icon in app['icons']:
            with Image.open(settings.BASE_DIR / icon['src'].lstrip('/')) as picture:
                self.assertEqual('{}x{}'.format(*picture.size), icon['sizes'])
        for shortcut in app['shortcuts']:
            self.assertIn(self.client.get(shortcut['url']).status_code, (200, 302))
        self.assertContains(self.client.get('/'), 'data-install')
        for path in ('/', '/admin/login/'):  # an iPhone never offers it, so the steps are on the page
            self.assertContains(self.client.get(path), 'Add to Home Screen')
        self.assertContains(self.client.get('/?lang=bn'), 'Add to Home Screen বাছুন')
        self.assertEqual(self.client.get('/health/').content, b'ok')

    def test_customers_are_listed_but_never_the_clinics_own_account(self):
        self.client.force_login(self.staff)
        page = self.client.get('/admin/customers/')
        self.assertContains(page, f'/admin/customers/{self.user.pk}/')
        self.assertNotContains(page, f'/admin/customers/{self.staff.pk}/')
        self.assertEqual(self.client.get(f'/admin/customers/{self.staff.pk}/').status_code, 404)
        self.assertEqual(self.client.post(f'/admin/customers/{self.user.pk}/delete/').status_code, 404)
        self.assertEqual(self.client.get('/admin/customers/new/').status_code, 404)

    def test_a_new_type_is_made_while_adding_a_product(self):
        self.client.force_login(self.staff)
        values = {'name': 'Bird cage', 'price': '900', 'stock_quantity': '2', 'short_description': 'Steel', 'is_active': 'on',
                  'target_pet': Product._meta.get_field('target_pet').default}
        self.assertContains(self.client.post('/admin/products/new/', values), 'Choose a type')
        for name, new in (('Bird cage', 'Cages'), ('Cat cage', ' cages ')):
            saved = self.client.post('/admin/products/new/', {**values, 'name': name, 'new_type': new})
            self.assertEqual(saved.status_code, 302, getattr(saved, 'context', None) and saved.context['form'].errors)
        self.assertEqual(Category.objects.filter(name__iexact='cages').count(), 1)
        self.assertEqual(Category.objects.get(name='Cages').products.count(), 2)

    def test_nobody_can_take_the_admin_email(self):
        self.staff.delete()
        mail = 'ProfessorsVetAndPetCare@gmail.com'
        made = self.api.post('/api/v1/auth/register/', {
            'full_name': 'X', 'email': mail, 'phone': '01911000009', 'password': 'long-Pass-99'}, format='json')
        self.assertEqual(made.status_code, 400)
        self.sign_in(self.user)
        self.assertEqual(self.api.patch('/api/v1/me/', {'email': mail}, format='json').status_code, 400)
        self.client.force_login(self.user)
        self.client.post('/accounts/dashboard/', {
            'update_profile': 1, 'first_name': 'R', 'last_name': 'A', 'email': mail, 'phone': '01711000001', 'city': 'R'})
        self.user.refresh_from_db()
        self.assertEqual(self.user.email, 'rima@example.com')

    def test_the_admin_cannot_lock_themselves_out_by_changing_email(self):
        self.sign_in(self.staff)
        self.assertEqual(self.api.patch('/api/v1/me/', {'email': 'new@example.com'}, format='json').status_code, 400)
        self.assertEqual(self.api.patch('/api/v1/me/', {'full_name': 'Clinic', 'email': self.staff.email},
                                        format='json').status_code, 200)

    def test_guessing_passwords_is_stopped_on_every_login_form(self):
        wrong = {'login_credential': 'rima@example.com', 'password': 'nope'}
        for _ in range(8):
            self.client.post('/accounts/login/', wrong)
        self.client.post('/accounts/login/', {**wrong, 'password': 'pass-Rima-77'})
        self.assertNotIn('_auth_user_id', self.client.session)
        blocked = self.api.post('/api/v1/auth/login/', {'credential': '01711000001', 'password': 'pass-Rima-77'},
                                format='json')
        self.assertEqual(blocked.status_code, 400)
        cache.clear()
        self.client.post('/accounts/login/', {**wrong, 'password': 'pass-Rima-77'})
        self.assertIn('_auth_user_id', self.client.session)

    def test_seed_makes_one_admin_and_keeps_a_changed_password(self):
        self.staff.set_password('Changed-Pass-1')
        self.staff.save()
        call_command('seed_data', stdout=io.StringIO())
        self.staff.refresh_from_db()
        self.assertTrue(self.staff.check_password('Changed-Pass-1'))
        self.assertEqual(CustomUser.objects.filter(is_staff=True).count(), 1)


class PaymentBase(Base):
    def order(self, **extra):
        return Order.objects.create(**{
            'full_name': 'Rima', 'email': 'r@example.com', 'phone': '01711000001', 'shipping_address': 'R',
            'total_amount': 500, 'payment_method': 'BKASH', 'payment_status': 'SUBMITTED',
            'transaction_id': 'TRX1234567', **extra})

    def act(self, order, action, **data):
        return self.api.post(f'/api/v1/staff/payments/order/{order.pk}/', {'action': action, **data}, format='json')

    def setUp(self):
        super().setUp()
        self.sign_in(self.staff)


class PaymentTests(PaymentBase):
    def test_approving_marks_paid_confirms_and_records_who(self):
        order = self.order()
        before = self.api.get('/api/v1/staff/payments/').data
        self.assertEqual([r['transaction_id'] for r in before['results']], ['TRX1234567'])
        self.assertEqual(self.act(order, 'approve').data, {'payment_status': 'PAID', 'status': 'CONFIRMED'})
        self.act(order, 'approve')  # a double tap
        event = order.payment_events.get()
        self.assertEqual((event.staff, event.amount, event.status), (self.staff, 500, 'PAID'))
        totals = self.api.get('/api/v1/staff/payments/').data['totals']
        self.assertEqual((totals['today'], totals['month'], totals['to_check_count']), (500, 500, 0))

    def test_reject_then_customer_resends_then_refund(self):
        order = self.order()
        self.act(order, 'reject', note='TrxID not in our messages')
        order.refresh_from_db()
        self.assertEqual((order.payment_status, order.staff_note, order.status),
                         ('REJECTED', 'TrxID not in our messages', 'PENDING'))
        self.assertEqual(self.act(order, 'refund').status_code, 400)
        self.act(order, 'approve')
        self.act(order, 'refund')
        order.refresh_from_db()
        self.assertEqual(order.payment_status, 'REFUNDED')
        self.assertEqual(self.api.get('/api/v1/staff/payments/').data['totals']['month'], 0)
        self.assertEqual(self.act(order, 'approve').status_code, 400)

    def test_money_for_a_cancelled_order_is_not_forgotten(self):
        order = self.order(status='CANCELLED')
        self.assertEqual(self.api.get('/api/v1/staff/payments/').data['totals']['to_check_count'], 1)
        self.act(order, 'approve')
        order.refresh_from_db()
        self.assertEqual(order.status, 'CANCELLED')
        self.assertEqual(self.api.get('/api/v1/staff/payments/').data['totals']['refund_due'], 500)

    def test_a_prescription_order_still_waits_for_a_person(self):
        order = self.order(prescription_file='x.pdf')
        self.assertEqual(self.act(order, 'approve').data['status'], 'PENDING')

    def test_the_web_page_approves_visits_and_cash(self):
        visit = Appointment.objects.create(
            owner_name='Rima', owner_phone='01711000001', pet_name='Mini', pet_species='Cat', service_type='Checkup',
            appointment_date=timezone.localdate() + timedelta(days=3), appointment_time=time(17), symptoms='x',
            consultation_fee=300, payment_method='NAGAD', payment_status='SUBMITTED', transaction_id='NAG1234567')
        cash = self.order(payment_method='COD', payment_status='UNPAID', transaction_id=None)
        self.client.force_login(self.staff)
        self.assertContains(self.client.get('/admin/payments/'), 'NAG1234567')
        self.assertContains(self.client.get('/admin/payments/?status=collect'), 'Cash received')
        self.client.post(f'/admin/payments/visit/{visit.pk}/', {'action': 'approve'})
        self.client.post(f'/admin/payments/order/{cash.pk}/', {'action': 'approve'})
        visit.refresh_from_db()
        self.assertEqual((visit.payment_status, visit.is_paid, visit.status), ('PAID', True, 'CONFIRMED'))
        self.assertContains(self.client.get(f'/admin/visits/{visit.pk}/'), 'Payment history')
        self.assertContains(self.client.get('/admin/payments/?status=paid'), cash.order_number)
        self.client.force_login(self.user)
        self.assertEqual(self.client.post(f'/admin/payments/order/{cash.pk}/', {'action': 'refund'}).status_code, 403)


class SlipTests(PaymentBase):
    def test_slip_exists_only_after_approval_and_shows_the_payment(self):
        order = self.order(user=self.user)
        self.assertEqual(self.api.get(f'/api/v1/staff/orders/{order.pk}/').data['slip_url'], '')
        self.act(order, 'approve')
        url = self.api.get(f'/api/v1/staff/orders/{order.pk}/').data['slip_url']
        page = self.client.get(url)  # the signed link is enough, nobody has to log in
        for text in ('watermark', 'images/logo.png', 'TRX1234567', '৳500', order.order_number, 'Paid (পরিশোধিত)', 'bKash'):
            self.assertContains(page, text)
        self.assertIn('no-store', page['Cache-Control'])
        self.client.force_login(self.user)
        self.assertContains(self.client.get('/accounts/dashboard/?tab=orders'), 'Payment slip')
        self.assertContains(self.client.get(f'/shop/order/confirmation/{order.order_number}/'), 'Payment slip')
        self.act(order, 'refund')
        self.assertContains(self.client.get(url), 'Refunded')

    def test_slip_links_cannot_be_guessed_or_changed(self):
        order = self.order(payment_status='PAID')
        url = self.api.get(f'/api/v1/staff/orders/{order.pk}/').data['slip_url']
        self.assertEqual(self.client.get(url[:-3] + 'xx/').status_code, 404)
        self.assertEqual(self.client.get(f'/slip/{order.pk}/').status_code, 404)
        Order.objects.filter(pk=order.pk).update(payment_status='REJECTED')
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_visit_slip(self):
        visit = Appointment.objects.create(
            owner_name='Rima', owner_phone='01711000001', pet_name='Mini', pet_species='Cat', service_type='Checkup',
            appointment_date=timezone.localdate(), appointment_time=time(17), symptoms='x', consultation_fee=300)
        self.api.post(f'/api/v1/staff/payments/visit/{visit.pk}/', {'action': 'approve'}, format='json')
        url = self.api.get(f'/api/v1/staff/appointments/{visit.pk}/').data['slip_url']
        for text in ('Cash', 'Checkup, Mini', visit.booking_id, '৳300'):
            self.assertContains(self.client.get(url), text)


class SetupScriptTests(SimpleTestCase):
    LINK = 'postgresql://postgres.abcdefghijklmnopqrst:[YOUR-PASSWORD]@aws-0-ap-southeast-1.pooler.supabase.com:5432/postgres'

    def test_link_and_password_become_settings(self):
        values = setup_supabase.read_link(self.LINK, 'p@ss#1/x')
        self.assertIn(':p%40ss%231%2Fx@aws-0-ap-southeast-1.pooler', values['DATABASE_URL'])
        newer = self.LINK.replace('YOUR-PASSWORD', 'YOUR-DATABASE-PASSWORD').replace('aws-0-ap-southeast-1', 'aws-1-eu-west-1')
        self.assertEqual(setup_supabase.read_link(newer, 'x')['SUPABASE_S3_REGION'], 'eu-west-1')
        self.assertEqual(values['SUPABASE_URL'], 'https://abcdefghijklmnopqrst.supabase.co')
        self.assertEqual(values['SUPABASE_S3_REGION'], 'ap-southeast-1')
        for bad in ('', 'https://supabase.com', self.LINK.replace('aws-0-ap-southeast-1.pooler.supabase.com', 'evil.com')):
            with self.assertRaises(ValueError):
                setup_supabase.read_link(bad, 'x')

    def test_other_settings_stay(self):
        text = setup_supabase.update_env('SECRET_KEY=a\nDATABASE_URL=sqlite:///x\n# note\n', {'DATABASE_URL': 'new'})
        self.assertEqual(text, 'SECRET_KEY=a\n# note\nDATABASE_URL=new\n')


class WebsiteTests(Base):
    def test_public_pages_open(self):
        for page in ('/', '/shop/', f'/shop/product/{self.toy.slug}/', '/news/', '/gallery/', '/location/',
                     '/appointments/book/', '/shop/cart/', '/accounts/login/', '/accounts/password-reset/'):
            self.assertEqual(self.client.get(page).status_code, 200, page)

    def test_cart_coupon_and_checkout(self):
        self.client.force_login(self.user)
        self.client.post('/shop/cart/add/', {'product_id': self.food.id}, content_type='application/json')
        self.client.post('/shop/cart/', {'coupon': 'petfood15'})
        page = self.client.get('/shop/checkout/')
        total = page.context['quote'].total
        self.assertEqual(total, Decimal('3332.50'))
        done = self.client.post('/shop/checkout/', {
            'full_name': 'Rima', 'phone': '017', 'shipping_address': 'K', 'payment_method': 'BKASH',
            'transaction_id': 'ABC1234567', 'expected_total': str(total)}, follow=True)
        order = Order.objects.get()
        self.assertEqual((order.payment_status, order.total_amount, order.source), ('SUBMITTED', total, 'WEB'))
        self.assertContains(done, order.order_number)
        self.assertEqual(APIClient().get('/api/v1/me/orders/').status_code, 401)
        self.sign_in(self.user)
        self.assertEqual(self.api.get('/api/v1/me/orders/').data[0]['order_number'], order.order_number)
        for tab in ('profile', 'pets', 'appointments', 'orders', 'security'):
            self.assertEqual(self.client.get(f'/accounts/dashboard/?tab={tab}').status_code, 200)

    def test_website_booking(self):
        day = self.next_open_day()
        done = self.client.post('/appointments/book/', {
            'appointment_date': day.isoformat(), 'appointment_time': '17:00', 'owner_name': 'A', 'owner_phone': '01711000001',
            'pet_name': 'P', 'service_type': 'General Health Checkup', 'symptoms': 's', 'payment_method': 'COD'}, follow=True)
        self.assertEqual(done.status_code, 200)
        self.assertEqual(Appointment.objects.get().consultation_fee, 500)

    def test_login_does_not_redirect_to_other_sites(self):
        done = self.client.post('/accounts/login/?next=//evil.com', {
            'login_credential': 'rima@example.com', 'password': 'pass-Rima-77'})
        self.assertEqual(done.url, '/accounts/dashboard/')


class SupabaseTests(TestCase):
    def test_every_table_is_closed_to_the_supabase_web_api(self):
        if connection.vendor != 'postgresql':
            self.skipTest('PostgreSQL only')
        with connection.cursor() as cursor:
            cursor.execute("SELECT relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                           "WHERE nspname = 'public' AND relkind = 'r' AND NOT relrowsecurity")
            self.assertEqual(cursor.fetchall(), [])
