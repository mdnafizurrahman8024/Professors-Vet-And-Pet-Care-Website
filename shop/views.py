import json
from decimal import Decimal, InvalidOperation
from django.shortcuts import render, redirect, get_object_or_404
from django.http import Http404, JsonResponse
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.views.decorators.http import require_POST
from accounts.admin_access import is_clinic_admin
from .models import Category, PaymentMethod, Product, Order
from .cart import Cart
from .pricing import PricingError, find_coupon
from .services import place_order, resubmit_payment
from .slips import slip_url

def shop_home(request):
    categories = Category.objects.all()
    selected_category = request.GET.get('category')
    selected_pet = request.GET.get('pet')
    search_query = request.GET.get('q')
    sort_by = request.GET.get('sort', 'featured')

    products = Product.objects.filter(is_active=True).select_related('category')

    if selected_category:
        products = products.filter(category__slug=selected_category)

    if selected_pet:
        products = products.filter(Q(target_pet__iexact=selected_pet) | Q(target_pet='ALL'))

    if search_query:
        products = products.filter(
            Q(name__icontains=search_query) | Q(bangla__name__icontains=search_query) |
            Q(description__icontains=search_query) |
            Q(sku__icontains=search_query) |
            Q(manufacturer__icontains=search_query)
        )

    if sort_by == 'price_low':
        # Offers change prices by the minute, so sort by what the customer really pays.
        products = sorted(products, key=lambda p: p.current_price)
    elif sort_by == 'price_high':
        products = sorted(products, key=lambda p: p.current_price, reverse=True)
    elif sort_by == 'newest':
        products = products.order_by('-created_at')
    else:
        products = products.order_by('-is_featured', '-created_at')

    return render(request, 'shop/home.html', {
        'products': products,
        'categories': categories,
        'selected_category': selected_category,
        'selected_pet': selected_pet,
        'search_query': search_query,
        'sort_by': sort_by,
    })


def product_detail(request, slug):
    product = get_object_or_404(Product, slug=slug, is_active=True)
    related_products = Product.objects.filter(
        category=product.category, 
        is_active=True
    ).exclude(id=product.id)[:4]

    return render(request, 'shop/product_detail.html', {
        'product': product,
        'related_products': related_products,
    })


def _json_body(request):
    data = json.loads(request.body)
    return int(data.get('product_id')), data


@require_POST
def cart_add_ajax(request):
    try:
        product_id, data = _json_body(request)
        quantity = max(1, int(data.get('quantity', 1)))
    except (ValueError, TypeError):
        return JsonResponse({'status': 'error', 'message': 'Invalid request.'}, status=400)
    product = get_object_or_404(Product, id=product_id, is_active=True)
    cart = Cart(request)
    before = cart.quantity_of(product.id)
    if product.stock_quantity <= 0:
        return JsonResponse({'status': 'error', 'message': f"Sorry, '{product.name}' is out of stock."})
    if before >= product.stock_quantity:
        return JsonResponse({
            'status': 'error', 'message': f"All {product.stock_quantity} available are already in your cart."})
    now = cart.set_quantity(product, before + quantity)
    return JsonResponse({
        'status': 'success', 'message': f"Added '{product.name}' to the cart", 'cart_count': len(cart),
        'quantity_in_cart': now, 'remaining_stock': product.stock_quantity - now,
    })


@require_POST
def cart_update_ajax(request):
    try:
        product_id, data = _json_body(request)
    except (ValueError, TypeError):
        return JsonResponse({'status': 'error', 'message': 'Invalid request.'}, status=400)
    cart = Cart(request)
    current = cart.quantity_of(product_id)
    if not current:
        return JsonResponse({'status': 'error', 'message': 'Item not in cart'}, status=404)
    product = get_object_or_404(Product, id=product_id)
    action = data.get('action')
    if action == 'increase' and current >= product.stock_quantity:
        return JsonResponse({
            'status': 'error', 'message': f"Only {product.stock_quantity} available."})
    cart.set_quantity(product, {'increase': current + 1, 'decrease': current - 1}.get(action, 0))
    quote, _ = cart.quote()
    return JsonResponse({
        'status': 'success', 'cart_count': len(cart), 'cart_subtotal': str(quote.subtotal),
        'delivery_fee': str(quote.delivery_fee), 'total': str(quote.total),
    })


def cart_detail(request):
    cart = Cart(request)
    if request.method == 'POST':
        code = request.POST.get('coupon', '').strip().upper()
        cart.coupon = ''
        if code:
            try:
                find_coupon(code)
                cart.coupon = code
            except PricingError as error:
                messages.error(request, str(error))
        return redirect('cart_detail')
    quote, problem = cart.quote()
    if problem:
        messages.error(request, problem)
    return render(request, 'shop/cart.html', {'cart': cart, 'quote': quote})


def stock_api(request):
    """Current stock of the products on an open page: {id: count}."""
    ids = [int(x) for x in request.GET.get('ids', '').split(',') if x.isdigit()][:200]
    return JsonResponse(dict(Product.objects.filter(id__in=ids).values_list('id', 'stock_quantity')))


def check_stock_api(request, product_id):
    product = get_object_or_404(Product, id=product_id)
    return JsonResponse({
        'id': product.id,
        'stock_quantity': product.stock_quantity,
        'is_in_stock': product.is_in_stock,
        'status': product.stock_status,
        'price': str(product.current_price)
    })


def checkout_view(request):
    cart = Cart(request)
    quote, problem = cart.quote()
    if problem:
        messages.error(request, problem)
    if not quote.lines:
        messages.warning(request, "Your shopping cart is currently empty.")
        return redirect('shop_home')

    if request.method == 'POST':
        customer = {key: request.POST.get(key, '').strip() for key in (
            'full_name', 'email', 'phone', 'shipping_address', 'city', 'order_notes')}
        customer['city'] = customer['city'] or 'Rajshahi'
        try:
            expected = Decimal(request.POST.get('expected_total', ''))
        except InvalidOperation:
            expected = None
        try:
            if not (customer['full_name'] and customer['phone'] and customer['shipping_address']):
                raise PricingError('Please enter your name, phone number and delivery address.')
            order = place_order(
                items={product.id: quantity for product, quantity in cart.pairs()}, customer=customer,
                payment_method=request.POST.get('payment_method', ''),
                transaction_id=request.POST.get('transaction_id', ''), coupon_code=cart.coupon,
                prescription=request.FILES.get('prescription_file'),
                payment_proof=request.FILES.get('payment_proof'),
                user=request.user if request.user.is_authenticated else None, expected_total=expected)
        except PricingError as error:
            messages.error(request, str(error))
            quote, _ = cart.quote()
        else:
            cart.clear()
            request.session['orders'] = [*request.session.get('orders', []), order.order_number][-20:]
            return redirect('order_confirmation', order_number=order.order_number)

    return render(request, 'shop/checkout.html', {
        'cart': cart, 'quote': quote, 'form': request.POST,
        'payment_methods': PaymentMethod.objects.filter(is_active=True),
    })


def order_confirmation_view(request, order_number):
    order = get_object_or_404(Order, order_number=order_number)
    # The page shows an address and phone number, so only the person who ordered can open it.
    if order.order_number not in request.session.get('orders', []) and not (
            request.user.is_authenticated and (order.user_id == request.user.pk or is_clinic_admin(request.user))):
        raise Http404
    return render(request, 'shop/confirmation.html', {
        'order': order, 'slip_url': slip_url(order),
        'payment_methods': [m for m in PaymentMethod.objects.filter(is_active=True) if m.needs_transaction],
        'can_pay': (order.user_id and order.user_id == request.user.id and order.status != 'CANCELLED'
                    and order.payment_status in ('UNPAID', 'REJECTED')),
    })


@login_required
@require_POST
def order_payment_view(request, order_number):
    order = get_object_or_404(Order, order_number=order_number, user=request.user)
    try:
        resubmit_payment(order, request.POST.get('payment_method'), request.POST.get('transaction_id', ''),
                         request.FILES.get('payment_proof'))
        messages.success(request, 'Payment details sent. We will confirm soon.')
    except PricingError as error:
        messages.error(request, str(error))
    return redirect('order_confirmation', order_number=order_number)
