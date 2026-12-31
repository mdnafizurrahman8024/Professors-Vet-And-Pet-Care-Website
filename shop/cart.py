from .models import Product
from .pricing import PricingError, build_quote


class Cart:
    """Keeps only product ids and quantities in the session. Prices are always read live."""

    def __init__(self, request):
        self.session = request.session
        stored = self.session.get('cart')
        # Carts saved by the previous version held a dict per product.
        self.items = {
            str(pid): int(row['quantity'] if isinstance(row, dict) else row)
            for pid, row in (stored or {}).items()
        }
        self._products = None

    def save(self):
        self.session['cart'] = self.items
        self.session.modified = True
        self._products = None

    @property
    def coupon(self):
        return self.session.get('coupon', '')

    @coupon.setter
    def coupon(self, code):
        self.session['coupon'] = code

    def quantity_of(self, product_id):
        return self.items.get(str(product_id), 0)

    def set_quantity(self, product, quantity):
        quantity = min(quantity, product.stock_quantity)
        if quantity > 0:
            self.items[str(product.id)] = quantity
        else:
            self.items.pop(str(product.id), None)
        self.save()
        return max(quantity, 0)

    def clear(self):
        self.items = {}
        self.session.pop('cart', None)
        self.session.pop('coupon', None)
        self.session.modified = True

    def pairs(self):
        if self._products is None:
            self._products = {
                str(p.id): p for p in Product.objects.filter(
                    id__in=self.items, is_active=True).select_related('category')}
            gone = set(self.items) - set(self._products)
            if gone:  # deleted or hidden by staff since it was added
                self.items = {pid: qty for pid, qty in self.items.items() if pid not in gone}
                self.session['cart'] = self.items
        return [(self._products[pid], qty) for pid, qty in self.items.items() if pid in self._products]

    def quote(self):
        """Return (quote, coupon problem). A coupon that stopped working is dropped, never an error page."""
        try:
            return build_quote(self.pairs(), self.coupon), ''
        except PricingError as error:
            self.coupon = ''
            return build_quote(self.pairs()), str(error)

    def __len__(self):
        return sum(self.items.values())
