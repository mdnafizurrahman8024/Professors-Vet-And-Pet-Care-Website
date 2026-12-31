"""One place that decides prices, so the website and the app can never disagree."""
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from django.core.cache import cache
from django.db.models.signals import m2m_changed, post_delete, post_save
from django.utils import timezone

from core.models import ClinicInfo, NoticeOffer

_CACHE_KEY = 'automatic-offers'
_CACHE_SECONDS = 15
ZERO = Decimal('0')


class PricingError(Exception):
    """A message that is safe to show to the customer."""


def money(value):
    return Decimal(value).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)


def _load_offers():
    """Automatic offers (no coupon code) that target a product or category."""
    offers = NoticeOffer.objects.filter(is_active=True).prefetch_related('products')
    loaded = []
    for offer in offers:
        if offer.discount_code or not (offer.discount_percentage or offer.discount_amount or offer.offer_price):
            continue
        product_ids = {p.id for p in offer.products.all()}
        if product_ids or offer.category_id:
            loaded.append((offer, product_ids))
    return loaded


def _clear(*args, **kwargs):
    cache.delete(_CACHE_KEY)


post_save.connect(_clear, sender=NoticeOffer)
post_delete.connect(_clear, sender=NoticeOffer)
m2m_changed.connect(_clear, sender=NoticeOffer.products.through)


def _discounted(price, offer):
    if offer.offer_price:
        return min(price, offer.offer_price)
    if offer.discount_percentage:
        return money(price * (100 - offer.discount_percentage) / 100)
    return max(ZERO, price - (offer.discount_amount or ZERO))


def best_offer(product, fresh=False):
    """Return (price, offer). The offer is None when the normal sale price is lowest."""
    if fresh:
        cache.delete(_CACHE_KEY)
    offers = cache.get_or_set(_CACHE_KEY, _load_offers, _CACHE_SECONDS)
    now = timezone.now()
    regular = Decimal(product.price)
    price = regular
    if product.discount_price and product.discount_price < regular:
        price = Decimal(product.discount_price)
    winner = None
    for offer, product_ids in offers:
        if (offer.start_date and offer.start_date > now) or (offer.end_date and offer.end_date < now):
            continue
        # Chosen products win over the category, so one offer never applies wider than intended.
        applies = product.id in product_ids if product_ids else offer.category_id == product.category_id
        if applies:
            candidate = _discounted(regular, offer)
            if candidate < price:
                price, winner = candidate, offer
    return price, winner


@dataclass
class Quote:
    lines: list = field(default_factory=list)
    subtotal: Decimal = ZERO
    discount: Decimal = ZERO
    delivery_fee: Decimal = ZERO
    coupon_code: str = ''

    @property
    def total(self):
        return self.subtotal - self.discount + self.delivery_fee

    @property
    def needs_prescription(self):
        return any(line['product'].is_prescription_required for line in self.lines)


def find_coupon(code):
    code = (code or '').strip()
    if not code:
        return None
    offer = NoticeOffer.objects.live().filter(discount_code__iexact=code).prefetch_related('products').first()
    if not offer or not (offer.discount_percentage or offer.discount_amount):
        raise PricingError('This coupon code is not valid or has ended.')
    return offer


def coupon_discount(offer, lines):
    product_ids = {p.id for p in offer.products.all()}
    eligible = sum(
        (line['total'] for line in lines
         if (line['product'].id in product_ids if product_ids
             else offer.category_id in (None, line['product'].category_id))),
        ZERO)
    if eligible <= 0:
        raise PricingError('This coupon does not apply to the items in your cart.')
    if eligible < offer.min_order_amount:
        raise PricingError(f'This coupon needs at least ৳{offer.min_order_amount:.0f} of eligible items.')
    if offer.discount_percentage:
        return money(eligible * offer.discount_percentage / 100)
    return min(eligible, offer.discount_amount)


def build_quote(items, coupon_code='', fresh=False):
    """items: iterable of (product, quantity). Prices always come from the database."""
    quote = Quote()
    for product, quantity in items:
        price, offer = best_offer(product, fresh=fresh)
        fresh = False
        quote.lines.append({
            'product': product, 'quantity': quantity, 'price': price,
            'offer': offer, 'total': price * quantity,
        })
    if not quote.lines:
        return quote
    quote.subtotal = sum((line['total'] for line in quote.lines), ZERO)
    quote.delivery_fee = Decimal(ClinicInfo.current().delivery_fee)
    offer = find_coupon(coupon_code)
    if offer:
        quote.discount = coupon_discount(offer, quote.lines)
        quote.coupon_code = offer.discount_code
    return quote
