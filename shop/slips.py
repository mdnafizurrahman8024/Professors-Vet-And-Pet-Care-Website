"""The payment slip for an order or a visit, opened by a signed link that cannot be guessed."""
from django.core import signing
from django.http import Http404
from django.shortcuts import render
from django.urls import reverse

from appointments.models import Appointment
from core.models import ClinicInfo

from .models import Order

_SALT = 'payment-slip'
_DAYS = 30


def slip_url(item):
    """Empty until staff confirm the money, so a slip is always proof of payment."""
    if item.payment_status not in ('PAID', 'REFUNDED'):
        return ''
    kind = 'order' if isinstance(item, Order) else 'visit'
    return reverse('payment_slip', args=[signing.dumps([kind, item.pk], salt=_SALT)])


def payment_slip(request, token):
    try:
        kind, pk = signing.loads(token, salt=_SALT, max_age=_DAYS * 24 * 3600)
    except signing.BadSignature:
        raise Http404('This slip link is no longer valid. Open it again from your account.')
    item = (Order if kind == 'order' else Appointment).objects.filter(
        pk=pk, payment_status__in=('PAID', 'REFUNDED')).first()
    if not item:
        raise Http404
    event = item.payment_events.filter(status=item.payment_status).first()
    is_order = kind == 'order'
    if is_order:
        lines = [(f'{i.product_name} × {i.quantity}', i.total_price) for i in item.items.all()]
        if item.discount_amount:
            lines.append((f'Coupon {item.coupon_code}' if item.coupon_code else 'Discount', -item.discount_amount))
        if item.source != 'CLINIC':
            lines.append(('Delivery', item.delivery_fee))
    else:
        lines = [(f'{item.service_type}, {item.pet_name}', item.consultation_fee)]
    method = dict(Order.PAYMENT_METHOD_CHOICES).get(item.payment_method, item.payment_method)
    response = render(request, 'shop/payment_slip.html', {
        'clinic': ClinicInfo.current(), 'item': item, 'is_order': is_order, 'lines': lines,
        'refunded': item.payment_status == 'REFUNDED',
        'slip_number': f'PS-{event.pk:06d}' if event else item.pk,
        'reference': item.order_number if is_order else item.booking_id,
        'name': item.full_name if is_order else item.owner_name or item.pet_name,
        'phone': item.phone if is_order else item.owner_phone,
        'method': 'Cash' if item.payment_method == 'COD' else method.split(' (')[0].split(' Online')[0],
        'total': item.total_amount if is_order else item.consultation_fee,
        'confirmed_at': event.created_at if event else item.updated_at if is_order else item.created_at,
    })
    response['Cache-Control'] = 'private, no-store'
    response['Referrer-Policy'] = 'no-referrer'
    response['X-Robots-Tag'] = 'noindex'
    return response
