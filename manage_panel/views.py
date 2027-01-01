"""The clinic's admin at /admin/. It can be installed as an app on a phone or a computer."""
from functools import wraps
from urllib.parse import urlencode

from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import ProtectedError, Q
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_POST

from accounts.admin_access import is_clinic_admin
from accounts.codes import CLINIC_MINUTES, clinic_code
from api.staff import dashboard_numbers
from accounts.models import CustomUser, Pet
from appointments import services as booking
from appointments import care
from appointments.models import Appointment, ClosedDate, DoctorSchedule, Service
from appointments.prescription import prescription_url
from appointments.reminders import due_soon, mark_told
from appointments.services import BookingError, local_now
from community.models import Review
from core import demo
from core.models import ClinicInfo, NoticeOffer
from core.templatetags.clinic import t
from gallery.models import SurgeryCase, SurgeryCategory
from inbox.models import Message
from inbox.services import conversations, mark_read, read_by_clinic, write_to_customer
from news.models import NewsPost
from results.numbers import results
from results.research import write_csv
from results.views import for_charts
from shop.models import Category, Order, PaymentMethod, Product
from shop.pricing import PricingError
from shop import payments
from shop.payments import set_payment
from shop.slips import slip_url
from shop.services import counter_sale, set_order_status

from . import device, forms
from .templatetags.panel import AREAS


def staff_only(view):
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not is_clinic_admin(request.user):
            if request.user.is_authenticated:
                return device.log_in_page(request, refused=True)
            return redirect(f"{reverse('manage_login')}?{urlencode({'next': request.get_full_path()})}")
        return view(request, *args, **kwargs)
    return wrapper


def taka(value):
    return f'৳{value:,.0f}' if value is not None else ''


def offer_value(o):
    if o.discount_percentage:
        return f'{o.discount_percentage}% off'
    if o.discount_amount:
        return f'{taka(o.discount_amount)} off'
    return f'{taka(o.offer_price)} each' if o.offer_price else 'Notice only'


STATE = {'live': 'Live', 'upcoming': 'Scheduled', 'ended': 'Ended', 'off': 'Off'}

# key: (model, form, page title, singular, columns, search fields, can add and delete; 'delete' for delete only)
SECTIONS = {
    'products': (Product, forms.ProductForm, 'Products', 'product', [
        ('Product', lambda p: p.name), ('Category', lambda p: p.category.name),
        ('Price', lambda p: taka(p.current_price)), ('Stock', lambda p: p.stock_quantity or 'Out of stock'),
        ('Shop', lambda p: 'Visible' if p.is_active else 'Hidden')],
        ['name', 'sku', 'manufacturer'], True),
    'categories': (Category, forms.CategoryForm, 'Categories', 'category', [
        ('Category', lambda c: c.name), ('Products', lambda c: c.products.count())], ['name'], True),
    'offers': (NoticeOffer, forms.OfferForm, 'Offers and notices', 'offer', [
        ('Title', lambda o: o.title), ('Value', offer_value), ('Code', lambda o: o.discount_code or 'Automatic'),
        ('Starts', lambda o: o.start_date or 'Now'), ('Ends', lambda o: o.end_date or 'No end'),
        ('State', lambda o: STATE[o.schedule_state])], ['title', 'content', 'discount_code'], True),
    'news': (NewsPost, forms.NewsForm, 'News', 'post', [
        ('Title', lambda n: n.title), ('Type', lambda n: n.get_kind_display()),
        ('Published', lambda n: n.published_at), ('State', lambda n: 'Visible' if n.is_published else 'Hidden')],
        ['title', 'summary'], True),
    'cases': (SurgeryCase, forms.CaseForm, 'Surgery gallery', 'photo or video', [
        ('Case', lambda c: c.title), ('Type', lambda c: c.category.name), ('Date', lambda c: c.treatment_date),
        ('State', lambda c: 'Visible' if c.is_published else 'Hidden')], ['title', 'pet_name'], True),
    'case-categories': (SurgeryCategory, forms.CaseCategoryForm, 'Gallery groups', 'group', [
        ('Group', lambda c: c.name), ('In the gallery', lambda c: c.cases.count())], ['name'], True),
    'services': (Service, forms.ServiceForm, 'Services', 'service', [
        ('Service', lambda x: x.name), ('Booked as', lambda x: x.get_kind_display().split(' (')[0]),
        ('Minutes', lambda x: x.minutes or 'Default'),
        ('Fee', lambda x: taka(x.fee) if x.fee is not None else 'Default'),
        ('State', lambda x: 'On' if x.is_active else 'Off')], ['name', 'name_bn'], True),
    'reviews': (Review, forms.ReviewForm, 'Reviews', 'review', [
        ('Review', lambda x: f'{x.pet_name}: {x.problem}'), ('From', lambda x: str(x.user)),
        ('Helped', lambda x: f'{x.helped} / 5'), ('Treatment', lambda x: f'{x.treatment} / 5'),
        ('Service', lambda x: f'{x.service} / 5'), ('State', lambda x: x.get_status_display())],
        ['pet_name', 'problem', 'story'], 'delete'),
    'payment-methods': (PaymentMethod, forms.PaymentMethodForm, 'Payment methods', 'payment method', [
        ('Method', lambda m: m.name), ('Number', lambda m: m.account_number or 'Not needed'),
        ('Type', lambda m: m.account_type), ('State', lambda m: 'On' if m.is_active else 'Off')], ['name'], True),
    'schedule': (DoctorSchedule, forms.ScheduleForm, 'Weekly schedule', 'day', [
        ('Day', lambda d: d.get_day_of_week_display()), ('For', lambda d: d.get_kind_display().split(' (')[0]),
        ('Hours', lambda d: f'{d.start_time:%I:%M %p} to {d.end_time:%I:%M %p}' if d.is_available else 'Closed'),
        ('A time every', lambda d: f'{d.slot_duration_minutes} min')], [], False),
    'closed-days': (ClosedDate, forms.ClosedDateForm, 'Closed days', 'closed day', [
        ('Date', lambda c: c.date), ('Reason', lambda c: c.reason)], ['reason'], True),
    'customers': (CustomUser, forms.CustomerForm, 'Customers', 'customer', [
        ('Name', str), ('Phone', lambda u: u.phone), ('Email', lambda u: u.email),
        ('State', lambda u: 'On' if u.is_active else 'Off')], ['first_name', 'last_name', 'phone', 'email'], False),
}
# The kinds of products and photos are made while adding one; these pages only rename or delete them.
TYPES = {'products': 'categories', 'cases': 'case-categories'}
_IN_SETTINGS = AREAS[-1][-1]


def items_of(section):
    model = section_or_404(section)[0]
    # The clinic's own account is never in reach here.
    return model.objects.filter(is_staff=False).order_by('-date_joined') if section == 'customers' else model.objects.all()


def section_or_404(key):
    if key not in SECTIONS:
        raise Http404
    return SECTIONS[key]


@staff_only
def dashboard(request):
    today = local_now().date()
    numbers = dashboard_numbers()
    waiting = [
        ('visits_pending', t('booking requests to answer', 'বুকিংয়ের উত্তর বাকি'), '/admin/visits/?scope=request'),
        ('payments_to_check', t('payments to check', 'পেমেন্ট যাচাই বাকি'), '/admin/payments/'),
        ('orders_pending', t('new orders', 'নতুন অর্ডার'), '/admin/orders/?status=PENDING'),
        ('unread', t('new messages and alerts', 'নতুন মেসেজ ও খবর'), '/admin/messages/'),
        ('to_tell', t('owners to call about a vaccine or visit', 'জনকে টিকা বা ভিজিটের কথা জানাতে হবে'), '#due'),
        ('refund_due', t('refunds to send', 'টাকা ফেরত বাকি'), '/admin/payments/?status=refund'),
        ('reviews_pending', t('reviews to approve', 'রিভিউ অনুমোদন বাকি'), '/admin/reviews/'),
    ]
    due = due_soon()
    numbers['to_tell'] = sum(d['call_now'] for d in due)
    return render(request, 'manage/dashboard.html', {
        'active': 'dashboard', 'numbers': numbers,
        'todo': [{'count': numbers[key], 'text': text, 'url': url} for key, text, url in waiting if numbers[key]],
        'add': [{'icon': icon, 'text': text, 'url': url} for icon, text, url in (
            ('book', t('Patient', 'রোগী'), '/admin/visits/new/'), ('cart', t('Sale', 'বিক্রি'), '/admin/sale/'),
            ('shop', t('Product', 'পণ্য'), '/admin/products/new/'), ('offers', t('Offer', 'অফার'), '/admin/offers/new/'),
            ('camera', t('Photo or video', 'ছবি বা ভিডিও'), '/admin/cases/new/'), ('news', t('News', 'খবর'), '/admin/news/new/'))],
        'visits': Appointment.objects.filter(
            appointment_date=today, status__in=Appointment.ACTIVE_STATUSES).order_by('appointment_time'),
        'due': due,
        'low_stock': Product.objects.filter(is_active=True, stock_quantity__lte=5).order_by('stock_quantity')[:8],
    })


@staff_only
def item_list(request, section):
    model, _, title, singular, columns, search, editable = section_or_404(section)
    items = items_of(section)
    if section in ('products', 'cases'):
        items = items.select_related('category')
    query = request.GET.get('q', '').strip()
    if query and search:
        condition = Q()
        for name in search:
            condition |= Q(**{f'{name}__icontains': query})
            if name in getattr(model, 'BANGLA', ()):
                condition |= Q(**{f'bangla__{name}__icontains': query})
        items = items.filter(condition)
    page = Paginator(items, 30).get_page(request.GET.get('page'))
    rows = [{'pk': item.pk, 'image': getattr(item, 'image', None) or getattr(item, 'primary_image', None)
             or getattr(item, 'photo', None) or getattr(item, 'avatar', None),
             'name': columns[0][1](item), 'facts': [(heading, value) for heading, get in columns[1:]
                                                    if (value := get(item)) not in ('', None)]} for item in page]
    return render(request, 'manage/list.html', {
        'active': section, 'section': section, 'title': title, 'singular': singular, 'editable': editable is True,
        'rows': rows, 'page': page, 'query': query, 'searchable': bool(search), 'in_settings': section in _IN_SETTINGS,
        'types': TYPES.get(section), 'types_of': next((key for key, kind in TYPES.items() if kind == section), None),
    })


@staff_only
def item_form(request, section, pk=None):
    model, form_class, title, singular, _, _, editable = section_or_404(section)
    if pk is None and editable is not True:
        raise Http404
    item = get_object_or_404(items_of(section), pk=pk) if pk else None
    form = form_class(request.POST or None, request.FILES or None, instance=item)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Saved. The website and the app now show the change.')
        return redirect('manage_list', section=section)
    return render(request, 'manage/form.html', {
        'active': section, 'section': section, 'title': title, 'singular': singular,
        'form': form, 'item': item, 'can_delete': bool(editable), 'review': item if section == 'reviews' else None,
    })


@staff_only
@require_POST
def customer_code(request, pk):
    person = get_object_or_404(items_of('customers'), pk=pk, is_active=True)
    return render(request, 'manage/code.html', {
        'active': 'customers', 'person': person, 'code': clinic_code(person), 'minutes': CLINIC_MINUTES})


@staff_only
def settings_page(request):
    return render(request, 'manage/settings.html', {'active': 'settings'})


@staff_only
def demo_page(request):
    if request.method == 'POST':
        try:
            if request.POST.get('action') == 'remove':
                removed, kept = demo.remove()
                messages.success(request, t(f'Removed {removed} demo records.', f'{removed}টি ডেমো তথ্য সরানো হয়েছে।'))
                if kept:
                    messages.info(request, t(f'{kept} stayed, because their name no longer says demo.',
                                             f'{kept}টি রাখা হয়েছে, কারণ সেগুলোর নামে আর ডেমো লেখা নেই।'))
            else:
                messages.success(request, t(f'Added {demo.add()} demo records.', 'ডেমো তথ্য বসানো হয়েছে।'))
        except PricingError as error:
            messages.error(request, str(error))
        return redirect('manage_demo')
    return render(request, 'manage/demo.html', {'active': 'demo', 'count': demo.count()})


@staff_only
@require_POST
def item_delete(request, section, pk):
    model, *_, editable = section_or_404(section)
    if not editable:
        raise Http404
    try:
        get_object_or_404(model, pk=pk).delete()
        messages.success(request, 'Deleted.')
    except ProtectedError:
        messages.error(request, 'This is still in use. Move or delete what uses it first.')
    return redirect('manage_list', section=section)


@staff_only
def clinic(request):
    form = forms.ClinicForm(request.POST or None, request.FILES or None, instance=ClinicInfo.current())
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Clinic details saved.')
        return redirect('manage_clinic')
    return render(request, 'manage/form.html', {
        'active': 'clinic', 'title': 'Clinic details and fees', 'singular': 'details', 'form': form, 'item': True})


@staff_only
def orders(request):
    status = request.GET.get('status', '')
    items = Order.objects.all()
    if status == 'PAYMENT':
        items = items.filter(payment_status='SUBMITTED').exclude(status='CANCELLED')
    elif status:
        items = items.filter(status=status)
    query = request.GET.get('q', '').strip()
    if query:
        items = items.filter(Q(order_number__icontains=query) | Q(full_name__icontains=query)
                             | Q(phone__icontains=query) | Q(transaction_id__icontains=query))
    return render(request, 'manage/orders.html', {
        'active': 'orders', 'page': Paginator(items, 30).get_page(request.GET.get('page')), 'query': query,
        'status': status, 'filters': [('', 'All'), ('PAYMENT', 'Payment to check'), *[
            (code, label.split(' (')[0]) for code, label in Order.STATUS_CHOICES]]})


@staff_only
def order_detail(request, pk):
    order = get_object_or_404(Order, pk=pk)
    if request.method == 'POST':
        try:
            order = set_order_status(order, request.POST.get('status', order.status))
            set_payment(order, request.POST.get('payment_status', order.payment_status), request.user)
            order.staff_note = request.POST.get('staff_note', '')[:255]
            order.save(update_fields=['payment_status', 'staff_note', 'updated_at'])
            messages.success(request, 'Order updated.')
        except PricingError as error:
            messages.error(request, str(error))
        return redirect('manage_order', pk=pk)
    return render(request, 'manage/order.html', {
        'active': 'orders', 'order': order, 'slip_url': slip_url(order), 'events': order.payment_events.select_related('staff'), 'statuses': Order.STATUS_CHOICES,
        'payment_statuses': Order.PAYMENT_STATUS_CHOICES})


@staff_only
def payment_list(request):
    tab = request.GET.get('status') or 'check'
    query = request.GET.get('q', '')
    return render(request, 'manage/payments.html', {
        'active': 'payments', 'tab': tab, 'tabs': payments.TABS, 'query': query,
        'totals': payments.totals(), 'rows': payments.listing(tab, query)})


@staff_only
@require_POST
def payment_decide(request, kind, pk):
    done = {'approve': 'Payment approved.', 'reject': 'Marked as not found. The customer can send the TrxID again.',
            'refund': 'Refund recorded.'}
    action = request.POST.get('action', '')
    try:
        payments.decide(kind, pk, action, request.user)
        messages.success(request, done[action])
    except PricingError as error:
        messages.error(request, str(error))
    return redirect(f"{reverse('manage_payments')}?{urlencode({'status': request.GET.get('status', 'check')})}")


@staff_only
def visits(request):
    scope = request.GET.get('scope', 'upcoming')
    today = local_now().date()
    items = Appointment.objects.all()
    if scope == 'request':
        items = items.filter(status='PENDING', appointment_date__gte=today).order_by('created_at')
    elif scope == 'today':
        items = items.filter(appointment_date=today).order_by('appointment_time')
    elif scope == 'upcoming':
        items = items.filter(appointment_date__gte=today, status__in=Appointment.ACTIVE_STATUSES).order_by(
            'appointment_date', 'appointment_time')
    elif scope == 'surgery':
        items = items.filter(kind='SURGERY', appointment_date__gte=today, status__in=Appointment.ACTIVE_STATUSES).order_by(
            'appointment_date', 'appointment_time')
    elif scope == 'done':
        items = items.filter(status='COMPLETED')
    elif scope == 'nodisease':
        items = items.filter(status='COMPLETED', diagnosis='')
    elif scope == 'payment':
        items = items.filter(payment_status='SUBMITTED').exclude(status='CANCELLED')
    query = request.GET.get('q', '').strip()
    if query:
        items = items.filter(Q(booking_id__icontains=query) | Q(owner_name__icontains=query)
                             | Q(owner_phone__icontains=query) | Q(pet_name__icontains=query))
    return render(request, 'manage/visits.html', {
        'active': 'visits', 'page': Paginator(items, 30).get_page(request.GET.get('page')), 'query': query,
        'scope': scope, 'filters': [('upcoming', 'Upcoming'), ('request', 'To answer'), ('today', 'Today'), ('surgery', 'Surgeries'),
                                    ('payment', 'Payment to check'),
                                    ('done', 'Treated'),
                                    ('all', 'All')]})


@staff_only
def visit_form(request, pk=None):
    """One page for a booking and for a patient who walked in."""
    visit = get_object_or_404(Appointment, pk=pk) if pk else None
    values = request.POST
    if request.method == 'POST':
        try:
            with transaction.atomic():
                saved = booking.staff_save(request.POST, request.user, visit)
                if 'vaccine_list' in request.POST:
                    care.save_vaccines(saved, request.POST)
                care.remove_prescriptions(saved, request.POST.getlist('remove_prescription'))
                care.add_prescriptions(saved, request.FILES.getlist('prescriptions'))
            messages.success(request, 'Saved. You can change it at any time.')
            return redirect('manage_visit', pk=saved.pk)
        except (PricingError, BookingError) as error:
            messages.error(request, str(error))
            visit = get_object_or_404(Appointment, pk=pk) if pk else None
    elif visit:
        values = {key: getattr(visit, key) or '' for key in (*booking._STAFF_TEXT, 'status', 'payment_status', 'duration_minutes',
                                                          *booking._STAFF_CHOICES, 'weight_kg', 'temperature_c', 'research_ok')}
        values |= {'date': visit.appointment_date.isoformat(), 'time': f'{visit.appointment_time:%H:%M}',
                   'fee': f'{visit.consultation_fee:.0f}',
                   'follow_up_date': visit.follow_up_date.isoformat() if visit.follow_up_date else ''}
    else:
        now = local_now()
        values = {'date': now.date().isoformat(), 'time': f'{now:%H:%M}', 'status': 'COMPLETED', 'payment_status': 'PAID',
                  'fee': f'{ClinicInfo.current().consultation_fee:.0f}'}
    services = list(Service.objects.filter(is_active=True))
    return render(request, 'manage/visit.html', {
        'active': 'visits', 'visit': visit, 'v': values, 'INPUT': forms.INPUT, 'services': services,
        'service_names': [x.name for x in services], 'species': Pet.SPECIES_CHOICES,
        'genders': Appointment.GENDER_CHOICES, 'vaccinations': Appointment.VACCINATED_CHOICES,
        'outcomes': Appointment.OUTCOME_CHOICES, 'diagnoses': booking.diagnosis_choices(), 'clash': booking.overlapping(visit) if visit else [],
        'slip_url': slip_url(visit) if visit else '', 'prescription_url': prescription_url(visit) if visit else '',
        'vaccines': care.vaccine_rows(visit, request.POST if request.method == 'POST' else None),
        'had_before': care.had_before(visit) if visit else [], 'breed_types': Pet.BREED_TYPES,
        'photos': visit.prescriptions.all() if visit else [], 'updates': visit.updates.all() if visit else [],
        'today': local_now().date().isoformat(),
        'account': booking.account_with_phone(visit.owner_phone) if visit and not visit.user_id else None,
        'events': visit.payment_events.select_related('staff') if visit else [],
        'statuses': Appointment.STATUS_CHOICES, 'payment_statuses': Appointment.PAYMENT_STATUS_CHOICES})


@staff_only
@require_POST
def visit_update(request, pk):
    """How the pet is doing now. It can be added any day after the visit."""
    visit = get_object_or_404(Appointment, pk=pk)
    try:
        if request.POST.get('remove'):
            with transaction.atomic():
                care.remove_update(visit, request.POST['remove'])
            messages.success(request, 'Removed.')
        else:
            care.add_update(visit, request.POST, request.FILES.get('photo'))
            messages.success(request, 'The update is saved.')
    except (PricingError, BookingError) as error:
        messages.error(request, str(error))
    return redirect(f"{reverse('manage_visit', args=[pk])}#recovery")


@staff_only
@require_POST
def reminder_told(request):
    pk = request.POST.get('id', '')
    if pk.isdigit():
        mark_told(request.POST.get('kind'), pk)
        messages.success(request, 'Marked as told.')
    return redirect('/admin/#due')


@staff_only
@require_POST
def visit_answer(request, pk):
    """Accept a request, offer another time, or refuse it. The owner is told at once."""
    done = {'accept': 'Accepted. The owner was told.', 'offer': 'The other time was sent to the owner.',
            'refuse': 'Refused. The owner was told.'}
    action = request.POST.get('action', '')
    try:
        day = parse_date(request.POST.get('date', ''))
    except ValueError:
        day = None
    try:
        visit = booking.answer_request(pk, action, day=day, time_text=request.POST.get('time', ''),
                                       note=request.POST.get('note', ''))
        warning = booking.offer_warning(visit)
        messages.success(request, warning or done[action])
        if not visit.user_id and not visit.owner_email:
            messages.error(request, 'This person has no account or email. Please call them.')
    except BookingError as error:
        messages.error(request, str(error))
    return redirect('manage_visit', pk=pk)


@staff_only
def inbox(request):
    if request.method == 'POST':
        pk = request.POST.get('id', '')
        alerts = Message.objects.unread_by_clinic().filter(automatic=True)
        mark_read(alerts.filter(pk=pk) if pk.isdigit() else alerts)
        return redirect('manage_inbox')
    query = request.GET.get('q', '')
    return render(request, 'manage/inbox.html', {
        'active': 'messages', 'talks': conversations(query), 'query': query,
        'alerts': Message.objects.filter(to_clinic=True, automatic=True).select_related('visit', 'order', 'user')[:60]})


@staff_only
def talk(request, user_id):
    person = get_object_or_404(CustomUser, pk=user_id)
    if request.method == 'POST':
        try:
            write_to_customer(person, request.POST.get('text'), request.user, request.FILES.get('photo'))
        except PricingError as error:
            messages.error(request, str(error))
        return redirect('manage_talk', user_id=user_id)
    lines = list(Message.objects.for_customer(person).select_related('visit', 'order')[:200])[::-1]
    page = render(request, 'manage/talk.html', {'active': 'messages', 'person': person, 'lines': lines, 'INPUT': forms.INPUT})
    read_by_clinic(person)
    return page


@staff_only
def research_file(request):
    response = HttpResponse(content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = f'attachment; filename="treatments-{local_now():%Y-%m-%d}.csv"'
    write_csv(response)
    return response


@staff_only
def sale(request):
    if request.method == 'POST':
        items = {int(key[4:]): int(value) for key, value in request.POST.items()
                 if key.startswith('qty_') and key[4:].isdigit() and value.isdigit() and int(value)}
        try:
            order = counter_sale(items=items, staff=request.user, customer=request.POST.get('full_name', ''),
                                 phone=request.POST.get('phone', ''), discount=request.POST.get('discount') or 0)
            messages.success(request, 'Sale saved. The stock is updated everywhere.')
            return redirect('manage_order', pk=order.pk)
        except PricingError as error:
            messages.error(request, str(error))
    return render(request, 'manage/sale.html', {
        'active': 'sale', 'INPUT': forms.INPUT, 'products': Product.objects.filter(is_active=True).order_by('name')})


@staff_only
def results_page(request):
    return render(request, 'manage/results.html', {
        'active': 'results', 'public': ClinicInfo.current().show_results,
        'data': for_charts(results(request.GET.get('month', ''), private=True))})


@staff_only
def booking_settings(request):
    form = forms.BookingForm(request.POST or None, instance=ClinicInfo.current())
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Saved. The website and the app follow it now.')
        return redirect('manage_booking')
    hours = list(DoctorSchedule.objects.all())
    return render(request, 'manage/booking.html', {'active': 'booking', 'form': form, 'groups': [
        ('Visit hours', 'Press a day to change its hours', [d for d in hours if d.kind == 'VISIT']),
        ('Surgery hours', 'A surgery also blocks the visits during it', [d for d in hours if d.kind == 'SURGERY'])]})


@staff_only
def order_file(request, pk, kind):
    order = get_object_or_404(Order, pk=pk)
    stored = order.prescription_file if kind == 'prescription' else order.payment_proof
    if not stored:
        raise Http404
    return FileResponse(stored.open('rb'), filename=stored.name.rsplit('/', 1)[-1])
