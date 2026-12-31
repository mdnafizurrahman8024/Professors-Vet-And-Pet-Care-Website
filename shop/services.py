"""Order and payment rules shared by the website, the app API and both admin panels."""
import re
import uuid
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.db.models import F
from PIL import Image

from appointments.models import Appointment
from inbox.services import tell_clinic, tell_customer

from .models import Order, OrderItem, PaymentMethod, Product
from .pricing import PricingError, build_quote

_ORDER_NEWS = {
    'CONFIRMED': ('is confirmed', 'নিশ্চিত হয়েছে'),
    'SHIPPED': ('is on its way', 'পাঠানো হয়েছে'),
    'DELIVERED': ('was delivered', 'পৌঁছে দেওয়া হয়েছে'),
    'CANCELLED': ('was cancelled', 'বাতিল হয়েছে'),
}
_TRX = re.compile(r'^[A-Z0-9-]{6,40}$')


def check_upload(upload, allow_pdf=False):
    """Accept only photos (and PDFs for prescriptions) up to 8 MB."""
    if not upload:
        return None
    if upload.size > 8 * 1024 * 1024:
        raise PricingError('The file is too large. Please use one under 8 MB.')
    head = upload.read(12)
    upload.seek(0)
    if allow_pdf and head.startswith(b'%PDF'):
        extension = '.pdf'
    else:
        try:
            with Image.open(upload) as image:
                extension = {'JPEG': '.jpg', 'PNG': '.png', 'WEBP': '.webp'}.get(image.format)
        except Exception:
            extension = None
        upload.seek(0)
    if not extension:
        raise PricingError('Please attach a JPG, PNG or WEBP photo' + (' or a PDF.' if allow_pdf else '.'))
    # A random name keeps the original file name private and the type honest.
    upload.name = f'{uuid.uuid4().hex}{extension}'
    return upload


def check_payment(method_code, transaction_id, exclude=None):
    """Validate a payment choice. Returns (method code, clean transaction id, payment status)."""
    method = PaymentMethod.objects.filter(code=method_code, is_active=True).first()
    if not method:
        raise PricingError('This payment method is not available right now.')
    if not method.needs_transaction:
        return method.code, '', 'UNPAID'
    trx = (transaction_id or '').strip().upper()
    if not _TRX.match(trx):
        raise PricingError('Enter the transaction ID from your payment message.')
    orders = Order.objects.filter(transaction_id__iexact=trx)
    visits = Appointment.objects.filter(transaction_id__iexact=trx)
    if isinstance(exclude, Order):
        orders = orders.exclude(pk=exclude.pk)
    elif isinstance(exclude, Appointment):
        visits = visits.exclude(pk=exclude.pk)
    if orders.exists() or visits.exists():
        raise PricingError('This transaction ID was already used.')
    # Staff confirm the money arrived before anything is marked as paid.
    return method.code, trx, 'SUBMITTED'


@transaction.atomic
def place_order(*, items, customer, payment_method, transaction_id='', coupon_code='',
                prescription=None, payment_proof=None, user=None, source='WEB', expected_total=None):
    """items: {product_id: quantity}. Raises PricingError with a message for the customer."""
    if not items:
        raise PricingError('Your cart is empty.')
    prescription = check_upload(prescription, allow_pdf=True)
    payment_proof = check_upload(payment_proof)
    # Lock in id order so two simultaneous orders cannot deadlock or oversell.
    products = {p.id: p for p in Product.objects.select_for_update().filter(
        id__in=items, is_active=True).order_by('id')}
    pairs = []
    for product_id, quantity in items.items():
        product = products.get(product_id)
        if not product:
            raise PricingError('An item in your cart is no longer available. Please review your cart.')
        if quantity < 1 or product.stock_quantity < quantity:
            raise PricingError(f"Only {product.stock_quantity} of '{product.name}' left. Please adjust your cart.")
        pairs.append((product, quantity))

    quote = build_quote(pairs, coupon_code, fresh=True)
    if expected_total is not None and quote.total != expected_total:
        raise PricingError(f'Prices changed. The new total is ৳{quote.total:.0f}. Please check and confirm again.')
    if quote.needs_prescription and not prescription:
        raise PricingError('Please attach a prescription. An item in your cart requires it.')
    method, trx, payment_status = check_payment(payment_method, transaction_id)

    order = Order.objects.create(
        user=user, subtotal=quote.subtotal, discount_amount=quote.discount, coupon_code=quote.coupon_code,
        delivery_fee=quote.delivery_fee, total_amount=quote.total, payment_method=method,
        payment_status=payment_status, transaction_id=trx or None, prescription_file=prescription,
        payment_proof=payment_proof, source=source, **customer)
    for line in quote.lines:
        OrderItem.objects.create(
            order=order, product=line['product'], product_name=line['product'].name,
            price=line['price'], quantity=line['quantity'], total_price=line['total'])
        Product.objects.filter(pk=line['product'].pk).update(stock_quantity=F('stock_quantity') - line['quantity'])
    waiting = f'\n{method} payment to check: {trx}' if payment_status == 'SUBMITTED' else ''
    tell_clinic('ORDER', f'New order {order.order_number}: ৳{order.total_amount:.0f}\n'
                f'{order.full_name}, {order.phone}, {order.city}{waiting}', order=order)
    if user:
        tell_customer('ORDER', f'We received your order {order.order_number}, ৳{order.total_amount:.0f}.',
                      f'আপনার অর্ডার {order.order_number} পেয়েছি, ৳{order.total_amount:.0f}।', order=order, email=False)
    return order


@transaction.atomic
def counter_sale(*, items, staff, customer='', phone='', discount=0):
    """A sale made at the clinic. It takes stock exactly like an online order, so every screen shows the same count."""
    from .payments import set_payment
    products = {p.id: p for p in Product.objects.select_for_update().filter(id__in=items).order_by('id')}
    if not items or len(products) != len(items):
        raise PricingError('Choose at least one product.')
    for pk, quantity in items.items():
        if quantity < 1 or products[pk].stock_quantity < quantity:
            raise PricingError(f"Only {products[pk].stock_quantity} of '{products[pk].name}' left.")
    subtotal = sum(products[pk].current_price * quantity for pk, quantity in items.items())
    try:
        discount = min(subtotal, max(Decimal(0), Decimal(str(discount or 0))))
    except InvalidOperation:
        raise PricingError('Enter the discount as a number.')
    order = Order.objects.create(
        full_name=customer.strip()[:150] or 'Counter sale', phone=phone.strip()[:20], email='', shipping_address='',
        subtotal=subtotal, discount_amount=discount, delivery_fee=0, total_amount=subtotal - discount,
        payment_method='COD', status='DELIVERED', source='CLINIC')
    for pk, quantity in items.items():
        price = products[pk].current_price
        OrderItem.objects.create(order=order, product=products[pk], product_name=products[pk].name,
                                 price=price, quantity=quantity, total_price=price * quantity)
        Product.objects.filter(pk=pk).update(stock_quantity=F('stock_quantity') - quantity)
    set_payment(order, 'PAID', staff)
    order.save()
    return order


def restock(product_id, seen, typed):
    """
    Stock typed into an admin form. The form may have been open while something sold,
    so only the difference the person made is applied. Returns the stock to save.
    """
    current = Product.objects.select_for_update().values_list('stock_quantity', flat=True).get(pk=product_id)
    return max(0, current + typed - seen)


@transaction.atomic
def set_order_status(order, status):
    """Change an order's status, returning stock once when it is cancelled."""
    order = Order.objects.select_for_update().get(pk=order.pk)
    if status not in dict(Order.STATUS_CHOICES):
        raise PricingError('Unknown order status.')
    if order.status == status:
        return order
    if order.status == 'CANCELLED':
        raise PricingError('A cancelled order cannot be reopened. Please create a new order.')
    if status == 'CANCELLED':
        for item in order.items.exclude(product=None):
            Product.objects.filter(pk=item.product_id).update(stock_quantity=F('stock_quantity') + item.quantity)
    order.status = status
    order.save(update_fields=['status', 'updated_at'])
    if status in _ORDER_NEWS:
        english, bengali = _ORDER_NEWS[status]
        tell_customer('ORDER', f'Order {order.order_number} {english}.', f'অর্ডার {order.order_number} {bengali}।', order=order)
    return order


def resubmit_payment(target, method_code, transaction_id, proof=None):
    """Let a customer send payment details again for an unpaid order or visit."""
    if target.status == 'CANCELLED' or target.payment_status not in ('UNPAID', 'REJECTED'):
        raise PricingError('Payment details cannot be changed now.')
    method, trx, status = check_payment(method_code, transaction_id, exclude=target)
    target.payment_method, target.transaction_id, target.payment_status = method, trx, status
    if isinstance(target, Order) and proof:
        target.payment_proof = check_upload(proof)
    target.save()
    if status == 'SUBMITTED':
        is_order = isinstance(target, Order)
        tell_clinic('PAYMENT', f'{method} payment to check for {target.order_number if is_order else target.booking_id}\nTrxID {trx}',
                    **{'order' if is_order else 'visit': target})
    return target
