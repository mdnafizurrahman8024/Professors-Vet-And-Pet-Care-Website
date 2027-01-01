"""Every payment in one place: orders and visits, with the steps staff can take."""
from datetime import timedelta

from django.db import transaction
from django.db.models import Count, Q, Sum
from django.urls import reverse
from django.utils import timezone

from appointments.models import Appointment
from inbox.services import tell_customer

from .models import Order, PaymentEvent
from .pricing import PricingError
from .slips import slip_url

TABS = [
    ('check', 'To check'), ('collect', 'Cash to collect'), ('paid', 'Paid'),
    ('refund', 'Refund due'), ('rejected', 'Not found'), ('refunded', 'Refunded'), ('all', 'All'),
]

# action: (new status, statuses it is allowed from)
ACTIONS = {
    'approve': ('PAID', ('SUBMITTED', 'UNPAID', 'REJECTED')),
    'reject': ('REJECTED', ('SUBMITTED',)),
    'refund': ('REFUNDED', ('PAID',)),
}

_NEWS = {
    'PAID': ('We received the payment for {}. The slip is in your account.', '{}-এর পেমেন্ট পেয়েছি। স্লিপ আপনার অ্যাকাউন্টে আছে।'),
    'REJECTED': ('We could not find the payment for {}. Please check the transaction ID and send it again.',
                 '{}-এর পেমেন্ট খুঁজে পাইনি। TrxID দেখে আবার পাঠান।'),
    'REFUNDED': ('The payment for {} was refunded.', '{}-এর টাকা ফেরত দেওয়া হয়েছে।'),
}

_FILTERS = {
    # Money may have arrived even when the customer cancelled afterwards, so cancelled ones stay here.
    'check': Q(payment_status='SUBMITTED'),
    'collect': Q(payment_status='UNPAID') & ~Q(status='CANCELLED'),
    'paid': Q(payment_status='PAID') & ~Q(status='CANCELLED'),
    'refund': Q(payment_status='PAID', status='CANCELLED'),
    'rejected': Q(payment_status='REJECTED'),
    'refunded': Q(payment_status='REFUNDED'),
    'all': Q(),
}


def _querysets(tab):
    condition = _FILTERS.get(tab, Q())
    visits = Appointment.objects.filter(condition)
    if tab == 'collect':  # surgery without a price yet
        visits = visits.exclude(consultation_fee=0)
    return Order.objects.filter(condition), visits


def _row(item):
    is_order = isinstance(item, Order)
    method = dict(Order.PAYMENT_METHOD_CHOICES).get(item.payment_method, item.payment_method).split(' (')[0]
    return {
        'kind': 'order' if is_order else 'visit', 'id': item.pk,
        'reference': item.order_number if is_order else item.booking_id,
        'name': item.full_name if is_order else item.owner_name or item.pet_name,
        'phone': item.phone if is_order else item.owner_phone,
        'amount': item.total_amount if is_order else item.consultation_fee,
        'method': item.payment_method,
        'method_name': 'Cash' if item.payment_method == 'COD' else method,
        'transaction_id': item.transaction_id or '', 'payment_status': item.payment_status,
        'payment_label': item.get_payment_status_display(), 'cancelled': item.status == 'CANCELLED',
        'has_proof': bool(is_order and item.payment_proof), 'created_at': item.created_at,
        'slip_url': slip_url(item),
        'actions': [name for name, (_, allowed) in ACTIONS.items()
                    if item.payment_status in allowed and not (
                        name == 'approve' and item.status == 'CANCELLED' and item.payment_status != 'SUBMITTED')],
        'url': reverse('manage_order' if is_order else 'manage_visit', args=[item.pk]),
    }


def listing(tab='check', query='', limit=200):
    orders, visits = _querysets(tab)
    query = query.strip()
    if query:
        orders = orders.filter(Q(order_number__icontains=query) | Q(full_name__icontains=query)
                               | Q(phone__icontains=query) | Q(transaction_id__icontains=query))
        visits = visits.filter(Q(booking_id__icontains=query) | Q(owner_name__icontains=query)
                               | Q(owner_phone__icontains=query) | Q(transaction_id__icontains=query))
    items = [*orders.order_by('-created_at')[:limit], *visits.order_by('-created_at')[:limit]]
    return [_row(i) for i in sorted(items, key=lambda i: i.created_at, reverse=True)[:limit]]


def _sums(tab):
    """The money and the number of payments in one tab."""
    orders, visits = _querysets(tab)
    found = [orders.aggregate(n=Sum('total_amount'), c=Count('pk')), visits.aggregate(n=Sum('consultation_fee'), c=Count('pk'))]
    return sum(f['n'] or 0 for f in found), sum(f['c'] for f in found)


def received_since(**moments):
    """Money confirmed since each moment and still kept, counted on the day staff confirmed it."""
    total = dict.fromkeys(moments, 0)
    for model, amount, link in ((Order, 'total_amount', 'order'), (Appointment, 'consultation_fee', 'visit')):
        events = PaymentEvent.objects.filter(status='PAID').exclude(**{link: None}).values(link)
        found = model.objects.filter(payment_status='PAID').aggregate(**{
            name: Sum(amount, filter=Q(pk__in=events.filter(created_at__gte=at))) for name, at in moments.items()})
        for name, value in found.items():
            total[name] += value or 0
    return total


def received(first, end=None):
    """
    (day, order or visit, amount) for all money confirmed from `first` up to `end` and still kept.
    A payment confirmed twice counts once, on the last day.
    """
    events = PaymentEvent.objects.filter(status='PAID', created_at__date__gte=first).select_related('order', 'visit').order_by('created_at')
    latest = {(e.order_id, e.visit_id): e for e in events}
    for event in latest.values():
        item, day = event.order or event.visit, timezone.localdate(event.created_at)
        amount = item.total_amount if event.order_id else item.consultation_fee
        if item.payment_status == 'PAID' and amount and (end is None or day < end):
            yield day, item, amount


def totals():
    today = timezone.localtime(timezone.now()).replace(hour=0, minute=0, second=0, microsecond=0)
    to_check, to_check_count = _sums('check')
    refund_due, refund_due_count = _sums('refund')
    return {
        **received_since(today=today, month=today.replace(day=1), week=today - timedelta(days=6)),
        'to_check': to_check, 'to_check_count': to_check_count,
        'refund_due': refund_due, 'refund_due_count': refund_due_count,
    }


def set_payment(target, status, staff=None):
    """Change a payment and remember who did it. The caller saves the target."""
    if status not in dict(type(target).PAYMENT_STATUS_CHOICES):
        raise PricingError('Unknown payment status.')
    if target.payment_status == status:
        return
    target.payment_status = status
    is_order = isinstance(target, Order)
    PaymentEvent.objects.create(
        order=target if is_order else None, visit=None if is_order else target, status=status,
        amount=target.total_amount if is_order else target.consultation_fee,
        method=target.payment_method, transaction_id=target.transaction_id or '', staff=staff)
    if status in _NEWS and target.source != 'CLINIC':
        number = target.order_number if is_order else target.booking_id
        english, bengali = _NEWS[status]
        tell_customer('PAYMENT', english.format(number), bengali.format(number), **{'order' if is_order else 'visit': target})


@transaction.atomic
def decide(kind, pk, action, staff, note=''):
    """Approve, reject or refund one payment."""
    model = {'order': Order, 'visit': Appointment}.get(kind)
    if not model or action not in ACTIONS:
        raise PricingError('Unknown payment action.')
    item = model.objects.select_for_update().filter(pk=pk).first()
    if not item:
        raise PricingError('This payment no longer exists.')
    status, _ = ACTIONS[action]
    if item.payment_status == status:
        return item
    if action not in _row(item)['actions']:
        raise PricingError('This payment was already handled. Please refresh the list.')
    set_payment(item, status, staff)
    # The money is in, so the clinic accepts it. A prescription still needs a person to read it.
    # A visit with another time on offer still waits for the owner.
    if action == 'approve' and item.status == 'PENDING' and not (
            getattr(item, 'prescription_file', None) or getattr(item, 'offer', None)):
        item.status = 'CONFIRMED'
        if kind == 'visit':
            from appointments.services import tell_accepted
            tell_accepted(item)
    if note.strip() and kind == 'order':
        item.staff_note = note.strip()[:255]
    item.save()
    return item
