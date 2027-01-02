"""The admin's cash book, its quick pages for hours and services, and the customer's page."""
from datetime import timedelta
from decimal import Decimal

from django.urls import get_resolver
from django.utils import timezone

from accounts.models import Pet
from appointments.models import Appointment, ClosedDate, DoctorSchedule, Service
from core.models import ClinicInfo, DemoItem
from ledger import book
from ledger.models import Entry
from shop import payments
from shop.models import Order

from .tests import Base, photo


def as_sent(page):
    """What the browser would send when Save is pressed without a change."""
    sent, context = {}, page.context
    forms = [context['form'], context['closed'], *(f for g in context['groups'] for f in (*g['days'], g['rules']))] if 'closed' in context \
        else [context['fee'], context['new'], *(r for _, _, rows in context['groups'] for r in rows)]
    for form in forms:
        for box in form:
            value = box.value()
            if value is True:
                sent[box.html_name] = 'on'
            elif value not in (None, False, ''):
                sent[box.html_name] = value
        if form.prefix and form.prefix.startswith('s'):
            sent[f'{form.prefix}-row'] = '1'
    return sent


class AccountsTests(Base):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.staff)
        self.today = timezone.localdate()

    def add(self, category, amount, day=None, **more):
        kind = 'income' if 'INCOME' in category else 'cost'
        return self.client.post(f'/admin/accounts/{kind}/', {'category': category, 'amount': amount, 'day': (day or self.today).isoformat(), **more})

    def test_income_comes_by_itself_and_costs_are_written(self):
        self.client.post('/admin/sale/', {f'qty_{self.toy.id}': '1'})
        order = Order.objects.get()
        visit = Appointment.objects.create(
            pet_name='Mini', owner_name='Secret Owner', service_type='x', symptoms='x', status='COMPLETED', consultation_fee=500,
            appointment_date=self.today, appointment_time='11:00')
        payments.decide('visit', visit.pk, 'approve', self.staff)
        self.assertRedirects(self.add('MEDICINE', '300.50', note='=Vaccines'), f'/admin/accounts/cost/?month={self.today:%Y-%m}')
        self.add('OTHER_INCOME', '100')
        month = book.month_book(book.month_start())
        self.assertEqual((month['income'], month['cost']), (order.total_amount + 600, Decimal('300.50')))
        self.assertEqual(month['left'], month['income'] - month['cost'])
        self.assertEqual(book.year(book.month_start())[-1]['income'], month['income'])
        self.assertEqual(book.today_sums()['income'], month['income'])
        page = self.client.get('/admin/accounts/')
        self.assertContains(page, order.order_number)
        self.assertContains(page, visit.booking_id)
        # Costs and income each have their own page, with only their own lines and kinds.
        cost, income = (self.client.get(f'/admin/accounts/{kind}/') for kind in ('cost', 'income'))
        self.assertEqual((cost.context['month']['total'], income.context['month']['total']), (month['cost'], month['income']))
        self.assertContains(income, visit.booking_id)
        self.assertNotContains(cost, visit.booking_id)
        self.assertContains(cost, '=Vaccines')
        self.assertNotContains(income, '=Vaccines')
        sheet = self.client.get('/admin/accounts/month.csv').content.decode()
        self.assertIn("'=Vaccines", sheet)  # never a formula
        self.assertIn(visit.booking_id, sheet)
        self.assertNotIn('Secret Owner', sheet)
        # A refund leaves the income again, and the results page counts the same money.
        visit.refresh_from_db()
        payments.set_payment(visit, 'REFUNDED', self.staff)
        visit.save()
        self.assertEqual(book.month_book(book.month_start())['income'], order.total_amount + 100)
        from results.numbers import results
        self.assertEqual(results(private=True)['money'], order.total_amount)

    def test_lines_can_be_changed_with_a_receipt_and_deleted(self):
        self.add('RENT', '8000', receipt=photo())
        entry = Entry.objects.get()
        self.assertEqual(entry.staff, self.staff)
        self.assertEqual(self.client.get(f'/admin/accounts/{entry.pk}/receipt/').status_code, 200)
        storage, first = entry.receipt.storage, entry.receipt.name
        self.assertNotIn('/media/', self.client.get(f'/admin/accounts/{entry.pk}/').content.decode())
        self.client.post(f'/admin/accounts/{entry.pk}/', {'category': 'RENT', 'amount': '9000', 'day': self.today.isoformat()})
        entry.refresh_from_db()
        self.assertEqual((entry.amount, entry.receipt.name), (9000, first))
        self.client.post(f'/admin/accounts/{entry.pk}/', {
            'category': 'RENT', 'amount': '9000', 'day': self.today.isoformat(), 'receipt': photo()})
        self.assertFalse(storage.exists(first))
        entry.refresh_from_db()
        self.assertEqual(self.client.get(f'/admin/accounts/{entry.pk}/delete/').status_code, 405)
        self.client.post(f'/admin/accounts/{entry.pk}/delete/')
        self.assertFalse(Entry.objects.exists())
        self.assertFalse(storage.exists(entry.receipt.name))

    def test_wrong_lines_are_refused(self):
        for category, amount, day in (('RENT', '0', self.today), ('RENT', '', self.today), ('NOTHING', '5', self.today),
                                      ('RENT', '5', self.today + timedelta(days=1))):
            self.assertEqual(self.add(category, amount, day).status_code, 200)
        self.assertEqual(self.add('RENT', '5', receipt=photo('x.html', b'<script>')).status_code, 200)
        self.assertFalse(Entry.objects.exists())
        for month in ('', 'x', '2999-01', '0000-00', '2026-02'):
            for page in ('', 'cost/', 'income/'):
                self.assertEqual(self.client.get(f'/admin/accounts/{page}', {'month': month}).status_code, 200, month)

    def test_nobody_else_sees_the_accounts(self):
        self.add('SALARY', '12345', receipt=photo())
        pk = Entry.objects.get().pk
        pages = ['', 'cost/', 'income/', 'month.csv', f'{pk}/', f'{pk}/receipt/', f'{pk}/delete/']
        for login in (False, True):
            self.client.logout()
            if login:
                self.client.force_login(self.user)
            for page in pages:
                self.assertIn(self.client.get(f'/admin/accounts/{page}').status_code, (302, 403), page)
                self.assertIn(self.client.post(f'/admin/accounts/{page}').status_code, (302, 403), page)
        self.assertTrue(Entry.objects.exists())
        ClinicInfo.objects.update(show_results=True)
        for path in ('/results/', '/api/v1/results/', '/api/v1/bootstrap/'):
            text = self.client.get(path).content.decode()
            self.assertNotIn('12345', text)
            self.assertNotIn('12,345', text)
        Entry.objects.get().receipt.delete()

    def test_every_page_but_today_has_a_way_back(self):
        self.add('RENT', '5')
        for path, above in (('visits/', ''), ('visits/new/', 'visits/'), ('products/new/', 'products/'), ('accounts/cost/', 'accounts/'),
                            (f'accounts/{Entry.objects.get().pk}/', 'accounts/'), ('booking/', ''), (f'customers/{self.user.pk}/', 'customers/'),
                            (f'messages/{self.user.pk}/', 'messages/'), ('sale/', ''), ('results/', ''), ('demo/', ''), ('device/', '')):
            self.assertContains(self.client.get(f'/admin/{path}'), f'<a href="/admin/{above}" data-back', msg_prefix=path)
        self.assertNotContains(self.client.get('/admin/'), 'data-back ')

    def test_every_admin_page_is_guarded(self):
        """A page added later without staff_only fails here."""
        self.client.force_login(self.user)
        open_to_all = {'manage_login', 'manage_logout', 'manage_manifest', 'manage_worker'}
        panel = next(p for p in get_resolver().url_patterns if str(p.pattern) == 'admin/')
        for pattern in panel.url_patterns:
            if pattern.name not in open_to_all:
                self.assertEqual(pattern.callback.__closure__ is not None and pattern.callback.__code__.co_name, 'wrapper', pattern.name)


class QuickPagesTests(Base):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.staff)

    def test_hours_of_the_week_and_days_off_with_one_save(self):
        sent = as_sent(self.client.get('/admin/booking/'))
        before = list(DoctorSchedule.objects.values())
        self.assertRedirects(self.client.post('/admin/booking/', sent), '/admin/booking/')
        self.assertEqual(list(DoctorSchedule.objects.values()), before)  # saving without a change changes nothing
        first, second, *_ = DoctorSchedule.objects.filter(kind='VISIT')
        DoctorSchedule.objects.filter(pk=second.pk).update(slot_duration_minutes=45)  # a day with its own minutes
        sent = as_sent(self.client.get('/admin/booking/'))
        off = timezone.localdate() + timedelta(days=5)
        sent |= {f'day{first.pk}-start_time': '10:00', f'day{first.pk}-end_time': '14:30', 'closed-date': off.isoformat(), 'closed-reason': 'Eid'}
        sent.pop(f'day{second.pk}-is_available', None)
        self.assertRedirects(self.client.post('/admin/booking/', sent), '/admin/booking/')
        first.refresh_from_db(), second.refresh_from_db()
        self.assertEqual((f'{first.start_time:%H:%M}', f'{first.end_time:%H:%M}'), ('10:00', '14:30'))
        self.assertEqual((second.is_available, second.slot_duration_minutes), (False, 45))
        self.assertEqual(ClosedDate.objects.get().reason, 'Eid')
        sent = as_sent(self.client.get('/admin/booking/')) | {'VISIT-slot_duration_minutes': '30', 'open_again': ClosedDate.objects.get().pk}
        self.client.post('/admin/booking/', sent)
        self.assertEqual(set(DoctorSchedule.objects.filter(kind='VISIT').values_list('slot_duration_minutes', flat=True)), {30})
        self.assertFalse(ClosedDate.objects.exists())
        sent[f'day{first.pk}-end_time'] = '09:00'
        self.assertContains(self.client.post('/admin/booking/', sent), 'Closing time must be after opening time.')
        first.refresh_from_db()
        self.assertEqual(f'{first.end_time:%H:%M}', '14:30')

    def test_services_and_fees_with_one_save(self):
        page = self.client.get('/admin/services/')
        before = list(Service.objects.values())
        self.assertRedirects(self.client.post('/admin/services/', as_sent(page)), '/admin/services/')
        self.assertEqual(list(Service.objects.values()), before)
        one, two = Service.objects.all()[:2]
        sent = as_sent(page) | {f's{one.pk}-fee': '750', 'consultation_fee': '600', 'new-name': 'Nail trim', 'new-kind': 'VISIT', 'new-fee': '200'}
        sent.pop(f's{two.pk}-is_active')
        later = Service.objects.create(name='Made in the app meanwhile')
        self.client.post('/admin/services/', sent)
        for x in (one, two, later):
            x.refresh_from_db()
        self.assertEqual((one.fee, two.is_active, later.is_active), (750, False, True))
        self.assertEqual(ClinicInfo.current().consultation_fee, 600)
        self.assertEqual(Service.objects.get(name='Nail trim').fee, 200)
        names = [s['code'] for s in self.api.get('/api/v1/bootstrap/').data['services']]
        self.assertIn('Nail trim', names)
        self.assertNotIn(two.name, names)
        self.assertContains(self.client.post('/admin/services/', sent), 'already exists')


class PictureTests(Base):
    def test_photos_of_the_owner_and_the_pet_show_on_both_sides(self):
        pet = Pet.objects.create(owner=self.user, name='Mini', species='Cat')
        others = Pet.objects.create(owner=self.staff, name='Not mine')
        self.client.force_login(self.user)
        self.client.post('/accounts/dashboard/', {'change_photo': 1, 'avatar': photo()})
        self.client.post('/accounts/dashboard/', {'pet_photo': pet.pk, 'photo': photo()})
        self.assertEqual(self.client.post('/accounts/dashboard/', {'pet_photo': others.pk, 'photo': photo()}).status_code, 404)
        self.client.post('/accounts/dashboard/', {'pet_photo': pet.pk, 'photo': photo('x.html', b'<script>')})
        self.user.refresh_from_db(), pet.refresh_from_db(), others.refresh_from_db()
        self.assertFalse(others.photo)
        self.assertContains(self.client.get('/accounts/dashboard/'), self.user.avatar.url)
        self.assertContains(self.client.get('/accounts/dashboard/?tab=pets'), pet.photo.url)
        visit = Appointment.objects.create(user=self.user, pet=pet, pet_name='Mini', service_type='x', symptoms='x',
                                           appointment_date=timezone.localdate(), appointment_time='11:00')
        self.client.force_login(self.staff)
        self.assertContains(self.client.get('/admin/customers/'), self.user.avatar.url)
        for page in (f'customers/{self.user.pk}/', f'visits/{visit.pk}/'):
            shown = self.client.get(f'/admin/{page}')
            self.assertContains(shown, self.user.avatar.url)
            self.assertContains(shown, pet.photo.url)
        self.assertContains(self.client.get(f'/admin/messages/{self.user.pk}/'), self.user.avatar.url)
        self.user.avatar.delete(), pet.photo.delete()


class SearchEngineTests(Base):
    """What Google may list, and what it may not."""

    def test_list_of_pages_and_closed_doors(self):
        from shop.models import Product
        demo = Product.objects.filter(is_active=True).first()
        DemoItem.objects.create(model='shop.product', item=demo.pk)
        robots = self.client.get('/robots.txt').content.decode()
        self.assertIn('Sitemap: http://testserver/sitemap.xml', robots)
        for path in ('/admin/', '/accounts/', '/api/', '/slip/', '/prescription/', '/messages/'):
            self.assertIn(f'Disallow: {path}\n', robots)
        pages = self.client.get('/sitemap.xml')
        self.assertEqual(pages['Content-Type'], 'application/xml')
        listed = pages.content.decode()
        self.assertIn('<loc>http://testserver/location/</loc>', listed)
        self.assertIn('<loc>http://testserver/location/?lang=bn</loc>', listed)
        self.assertNotIn(f'/shop/product/{demo.slug}/', listed)
        for private in ('/admin', '/accounts', '/messages', '/results'):
            self.assertNotIn(private, listed)
        self.assertContains(self.client.get(f'/shop/product/{demo.slug}/'), 'content="noindex"')

    def test_a_page_says_what_it_is(self):
        home = self.client.get('/').content.decode()
        self.assertIn('<meta name="description" content="Vet clinic in Rajshahi', home)
        self.assertIn('<link rel="canonical" href="http://testserver/">', home)
        self.assertNotIn('noindex', home)
        self.assertIn('"@type": "VeterinaryCare"', home)
        self.assertIn('"alternateName": ["PVPC Rajshahi", "pvpcrajshahi"]', home)
        self.assertNotIn('"telephone"', home)  # the clinic does not want its number on Google
        self.assertIn('name="google-site-verification"', home)
        self.assertIn('<link rel="canonical" href="http://testserver/?lang=bn">', self.client.get('/?lang=bn').content.decode())
        self.assertContains(self.client.get('/accounts/login/'), 'content="noindex"')
        self.assertNotContains(self.client.get('/accounts/login/'), 'rel="canonical"')

    def test_notices_can_move_and_the_logo_has_no_white_behind_it(self):
        home = self.client.get('/').content.decode()
        self.assertIn('@keyframes marquee', home)  # without it the notice stood still and was cut on a phone
        self.assertIn('images/mark.png', home)
        self.assertIn('images/mark-dark.png', home)

    def test_phone_number_stays_out_of_search_results(self):
        from core.templatetags.clinic import quiet_phone
        for number in ('+8801338848565', '01338848565', '01338-848565', '০১৩৩৮৮৪৮৫৬৫'):
            self.assertEqual(quiet_phone(f'<b>call {number} now'), f'&lt;b&gt;call <span data-nosnippet>{number}</span> now')
        for text in ('Order 2027-01-02 at 11:30', '৳1,200 for 20 tablets', ''):
            self.assertEqual(quiet_phone(text), text)

    def test_clinic_text_cannot_end_the_script(self):
        clinic = ClinicInfo.current()
        clinic.clinic_physical_address = '</script><b>x'
        clinic.save()
        self.assertNotIn('</script><b>x', self.client.get('/').content.decode())
