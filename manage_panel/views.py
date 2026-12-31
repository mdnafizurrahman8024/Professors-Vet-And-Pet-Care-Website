"""Staff panel at /manage/. It edits the same tables the app's admin section edits."""
from functools import wraps
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import ProtectedError, Q
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from accounts.admin_access import is_clinic_admin
from api.staff import dashboard_numbers
from appointments.models import Appointment, ClosedDate, DoctorSchedule
from appointments.services import local_now
from core.models import ClinicInfo, NoticeOffer
from gallery.models import SurgeryCase
from news.models import NewsPost
from shop.models import Category, Order, PaymentMethod, Product
from shop.pricing import PricingError
from shop import payments
from shop.payments import set_payment
from shop.slips import slip_url
from shop.services import set_order_status

from . import forms


def staff_only(view):
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path())
        if not is_clinic_admin(request.user):
            raise PermissionDenied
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

# key: (model, form, page title, singular, columns, search fields, can add or delete)
SECTIONS = {
    'products': (Product, forms.ProductForm, 'Products', 'product', [
        ('Product', lambda p: p.name), ('Category', lambda p: p.category.name),
        ('Price', lambda p: taka(p.current_price)), ('Stock', lambda p: p.stock_quantity),
        ('Shop', lambda p: 'Visible' if p.is_active else 'Hidden')],
        ['name', 'sku', 'manufacturer'], True),
    'categories': (Category, forms.CategoryForm, 'Categories', 'category', [
        ('Category', lambda c: c.name), ('Products', lambda c: c.products.count())], ['name'], True),
    'offers': (NoticeOffer, forms.OfferForm, 'Offers and notices', 'offer', [
        ('Title', lambda o: o.title), ('Value', offer_value), ('Code', lambda o: o.discount_code or 'Automatic'),
        ('Starts', lambda o: o.start_date or 'Now'), ('Ends', lambda o: o.end_date or 'No end'),
        ('State', lambda o: STATE[o.schedule_state])], ['title', 'content', 'discount_code'], True),
    'news': (NewsPost, forms.NewsForm, 'News and videos', 'post', [
        ('Title', lambda n: n.title), ('Type', lambda n: n.get_kind_display()),
        ('Published', lambda n: n.published_at), ('State', lambda n: 'Visible' if n.is_published else 'Hidden')],
        ['title', 'summary'], True),
    'cases': (SurgeryCase, forms.CaseForm, 'Surgery cases', 'case', [
        ('Case', lambda c: c.title), ('Type', lambda c: c.category.name), ('Date', lambda c: c.treatment_date),
        ('State', lambda c: 'Visible' if c.is_published else 'Hidden')], ['title', 'pet_name'], True),
    'payment-methods': (PaymentMethod, forms.PaymentMethodForm, 'Payment methods', 'payment method', [
        ('Method', lambda m: m.name), ('Number', lambda m: m.account_number or 'Not needed'),
        ('Type', lambda m: m.account_type), ('State', lambda m: 'On' if m.is_active else 'Off')], ['name'], True),
    'schedule': (DoctorSchedule, forms.ScheduleForm, 'Weekly schedule', 'day', [
        ('Day', lambda d: d.get_day_of_week_display()),
        ('Hours', lambda d: f'{d.start_time:%I:%M %p} to {d.end_time:%I:%M %p}' if d.is_available else 'Closed'),
        ('Per visit', lambda d: f'{d.slot_duration_minutes} min')], [], False),
    'closed-days': (ClosedDate, forms.ClosedDateForm, 'Closed days', 'closed day', [
        ('Date', lambda c: c.date), ('Reason', lambda c: c.reason)], ['reason'], True),
}


def section_or_404(key):
    if key not in SECTIONS:
        raise Http404
    return SECTIONS[key]


@staff_only
def dashboard(request):
    today = local_now().date()
    return render(request, 'manage/dashboard.html', {
        'active': 'dashboard', 'numbers': dashboard_numbers(),
        'visits': Appointment.objects.filter(
            appointment_date=today, status__in=Appointment.ACTIVE_STATUSES).order_by('appointment_time'),
        'orders': Order.objects.filter(status='PENDING')[:8],
        'low_stock': Product.objects.filter(is_active=True, stock_quantity__lte=5).order_by('stock_quantity')[:8],
    })


@staff_only
def item_list(request, section):
    model, _, title, singular, columns, search, editable = section_or_404(section)
    items = model.objects.all()
    if section in ('products', 'cases'):
        items = items.select_related('category')
    query = request.GET.get('q', '').strip()
    if query and search:
        condition = Q()
        for name in search:
            condition |= Q(**{f'{name}__icontains': query})
        items = items.filter(condition)
    page = Paginator(items, 30).get_page(request.GET.get('page'))
    rows = [{'pk': item.pk, 'image': getattr(item, 'image', None) or getattr(item, 'primary_image', None),
             'cells': [get(item) for _, get in columns]} for item in page]
    return render(request, 'manage/list.html', {
        'active': section, 'section': section, 'title': title, 'singular': singular, 'editable': editable,
        'headings': [name for name, _ in columns], 'rows': rows, 'page': page, 'query': query,
        'searchable': bool(search),
    })


@staff_only
def item_form(request, section, pk=None):
    model, form_class, title, singular, _, _, editable = section_or_404(section)
    if pk is None and not editable:
        raise Http404
    item = get_object_or_404(model, pk=pk) if pk else None
    form = form_class(request.POST or None, request.FILES or None, instance=item)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Saved. The website and the app now show the change.')
        return redirect('manage_list', section=section)
    return render(request, 'manage/form.html', {
        'active': section, 'section': section, 'title': title, 'singular': singular,
        'form': form, 'item': item, 'editable': editable,
    })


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
        messages.error(request, 'This is still used by products. Move or delete them first.')
    return redirect('manage_list', section=section)


@staff_only
def clinic(request):
    form = forms.ClinicForm(request.POST or None, instance=ClinicInfo.current())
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
    if scope == 'today':
        items = items.filter(appointment_date=today).order_by('appointment_time')
    elif scope == 'upcoming':
        items = items.filter(appointment_date__gte=today, status__in=Appointment.ACTIVE_STATUSES).order_by(
            'appointment_date', 'appointment_time')
    elif scope == 'payment':
        items = items.filter(payment_status='SUBMITTED').exclude(status='CANCELLED')
    query = request.GET.get('q', '').strip()
    if query:
        items = items.filter(Q(booking_id__icontains=query) | Q(owner_name__icontains=query)
                             | Q(owner_phone__icontains=query) | Q(pet_name__icontains=query))
    return render(request, 'manage/visits.html', {
        'active': 'visits', 'page': Paginator(items, 30).get_page(request.GET.get('page')), 'query': query,
        'scope': scope, 'filters': [('upcoming', 'Upcoming'), ('today', 'Today'),
                                    ('payment', 'Payment to check'), ('all', 'All')]})


@staff_only
def visit_detail(request, pk):
    visit = get_object_or_404(Appointment, pk=pk)
    if request.method == 'POST':
        try:
            if request.POST.get('status') in dict(Appointment.STATUS_CHOICES):
                visit.status = request.POST['status']
            set_payment(visit, request.POST.get('payment_status', visit.payment_status), request.user)
            visit.doctor_advice = request.POST.get('doctor_advice', '')
            visit.prescribed_medicines = request.POST.get('prescribed_medicines', '')
            visit.save()
            messages.success(request, 'Visit updated.')
        except PricingError as error:
            messages.error(request, str(error))
        return redirect('manage_visit', pk=pk)
    return render(request, 'manage/visit.html', {
        'active': 'visits', 'visit': visit, 'slip_url': slip_url(visit), 'events': visit.payment_events.select_related('staff'), 'statuses': Appointment.STATUS_CHOICES,
        'payment_statuses': Appointment.PAYMENT_STATUS_CHOICES})


@staff_only
def order_file(request, pk, kind):
    order = get_object_or_404(Order, pk=pk)
    stored = order.prescription_file if kind == 'prescription' else order.payment_proof
    if not stored:
        raise Http404
    return FileResponse(stored.open('rb'), filename=stored.name.rsplit('/', 1)[-1])
