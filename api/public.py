"""Endpoints the app uses for everyone: browsing, booking, ordering and the customer's own account."""
import json
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.validators import validate_email
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils.dateparse import parse_date
from rest_framework.authtoken.models import Token
from rest_framework.decorators import (
    api_view, permission_classes, throttle_classes)
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle

from accounts.admin_access import is_admin_email, is_clinic_admin
from accounts.backends import EmailOrPhoneBackend, clean_number, phone_variants
from accounts.codes import check_code, email_proven, find_user, new_password, reset_password, send_code
from accounts.google import google_user
from accounts.forms import BAD_PHONE, NEED_ONE, UserRegistrationForm, missing_contact
from accounts.models import CustomUser, Pet
from accounts.privacy import delete_account, is_yes
from accounts.views import customer_history
from appointments import services as booking
from appointments.models import Appointment, Vaccine
from appointments.reminders import add_vaccine
from community.models import Review
from community.services import add_review, toggle_like
from core.models import ClinicInfo, NoticeOffer
from core.words_bn import WORDS
from inbox.mail import can_email
from inbox.models import Device
from gallery.models import SurgeryCase, SurgeryCategory
from news.models import NewsPost
from results.numbers import results as clinic_results
from shop.models import Category, Order, PaymentMethod, Product
from shop.pricing import PricingError, build_quote
from shop.services import check_upload, place_order, resubmit_payment

from . import serializers as s


def throttle(scope):
    """A throttle class for one function-based view."""
    class Throttle(ScopedRateThrottle):
        def allow_request(self, request, view):
            self.scope = scope
            self.rate = self.get_rate()
            self.num_requests, self.duration = self.parse_rate(self.rate)
            return super(ScopedRateThrottle, self).allow_request(request, view)
    return throttle_classes([Throttle])


def many(serializer, queryset, request):
    return serializer(queryset, many=True, context={'request': request}).data


def profile(user, request):
    return {
        'id': user.id, 'first_name': user.first_name, 'last_name': user.last_name,
        'full_name': user.get_full_name() or user.username, 'email': user.email or '', 'phone': user.phone or '',
        'address': user.address or '', 'city': user.city, 'is_staff': is_clinic_admin(user),
        'avatar': request.build_absolute_uri(user.avatar.url) if user.avatar else None,
        'reminders_on': user.reminders_on, 'research_ok': user.research_ok,
        'history': customer_history(user), 'is_verified': user.is_verified, 'has_password': user.has_usable_password(),
    }


@api_view(['GET'])
@permission_classes([AllowAny])
def bootstrap(request):
    """Everything the app shows without signing in, in one request."""
    next_slot = booking.next_free_slot()
    return Response({
        'clinic': s.ClinicSerializer(ClinicInfo.current(), context={'request': request}).data,
        'is_open_now': booking.is_open_now(),
        'sign_in': {'google_client_id': settings.GOOGLE_CLIENT_ID, 'email_code': can_email()},
        'next_slot': next_slot,
        'services': [{'code': x.name, 'label': x.label, 'kind': x.kind, 'minutes': x.minutes, 'fee': x.fee,
                      'note': x.note, 'name_bn': x.name_bn, 'bangla': x.bangla} for x in booking.active_services()],
        'community': {**Review.objects.public().summary(),
                      'latest': many(s.ReviewSerializer, Review.objects.public().for_reader(None)[:8], request)},
        'offers': many(s.OfferSerializer, NoticeOffer.objects.live().prefetch_related('products'), request),
        'categories': many(s.CategorySerializer, Category.objects.all(), request),
        'products': many(s.ProductSerializer,
                         Product.objects.filter(is_active=True).select_related('category'), request),
        'cases': many(s.CaseSerializer,
                      SurgeryCase.objects.filter(is_published=True).select_related('category')[:100], request),
        'case_categories': many(s.CaseCategorySerializer, SurgeryCategory.objects.all(), request),
        'news': many(s.NewsSerializer, NewsPost.objects.visible()[:60], request),
        'payment_methods': many(s.PaymentMethodSerializer, PaymentMethod.objects.filter(is_active=True), request),
        # Bangla names of the diseases and vaccines that are stored in English.
        'words': {name: WORDS[name] for name in [*booking.COMMON_DIAGNOSES, *Vaccine.COMMON] if name in WORDS},
    })


@api_view(['GET'])
@permission_classes([AllowAny])
def slots(request):
    day = _day(request.query_params.get('date'))
    visit = None
    if request.user.is_authenticated and request.query_params.get('visit'):
        visit = Appointment.objects.filter(user=request.user, booking_id=request.query_params['visit']).first()
    found, message = booking.slots_for(day, request.query_params.get('service', ''), visit)
    return Response({'slots': found, 'message': message})


def _day(text):
    try:
        day = parse_date(text or '')
    except ValueError:
        day = None
    if not day:
        raise ValidationError('Please choose a valid date.')
    return day


# --- Account -----------------------------------------------------------------

@api_view(['POST'])
@permission_classes([AllowAny])
@throttle('login')
def login(request):
    user = EmailOrPhoneBackend().authenticate(
        request, username=str(request.data.get('credential', '')), password=str(request.data.get('password', '')))
    if not user:
        return Response({'message': 'Wrong email/phone or password. After several wrong tries, wait 15 minutes.'}, status=400)
    return _welcome(user, request)


def _welcome(user, request, **extra):
    token, _ = Token.objects.get_or_create(user=user)
    return Response({'token': token.key, 'user': profile(user, request), **extra})


@api_view(['POST'])
@permission_classes([AllowAny])
@throttle('code')
def ask_code(request):
    """Emails a one-time code. The answer is the same whether or not an account exists."""
    purpose = 'RESET' if request.data.get('purpose') == 'RESET' else 'LOGIN'
    send_code(find_user(str(request.data.get('credential', ''))), purpose)
    return Response({'message': 'If an account matches, a code is on its way to its email.'})


@api_view(['POST'])
@permission_classes([AllowAny])
@throttle('login')
def login_with_code(request):
    user = check_code(find_user(str(request.data.get('credential', ''))), 'LOGIN', request.data.get('code'))
    return _welcome(user, request, password_removed=email_proven(user))


@api_view(['POST'])
@permission_classes([AllowAny])
@throttle('login')
def reset_with_code(request):
    user = find_user(str(request.data.get('credential', '')))
    new = _good_password(request.data.get('new_password'), None)  # checked first, so the code is not wasted
    return _welcome(reset_password(user, request.data.get('code'), new), request)


@api_view(['POST'])
@permission_classes([AllowAny])
@throttle('login')
def login_with_google(request):
    return _welcome(google_user(request.data.get('id_token')), request)


@api_view(['POST'])
@throttle('code')
def verify_email(request):
    """Without a code it sends one. With a code it confirms the email."""
    if request.data.get('code'):
        check_code(request.user, 'VERIFY', request.data['code'])
        CustomUser.objects.filter(pk=request.user.pk).update(is_verified=True)
        request.user.is_verified = True
    else:
        send_code(request.user, 'VERIFY')
    return Response(profile(request.user, request))


def _good_password(text, user):
    try:
        validate_password(str(text or ''), user)
    except DjangoValidationError as error:
        raise ValidationError({'detail': error.messages[0]})
    return str(text)


@api_view(['POST'])
@permission_classes([AllowAny])
@throttle('login')
def register(request):
    data = {key: request.data.get(key, '') for key in ('full_name', 'email', 'phone', 'password')}
    form = UserRegistrationForm({**data, 'confirm_password': data['password']})
    if not form.is_valid():
        raise ValidationError({'detail': next(iter(form.errors.values()))[0]})
    first, _, last = form.cleaned_data['full_name'].strip().partition(' ')
    user = CustomUser.objects.create_user(
        email=form.cleaned_data['email'], phone=form.cleaned_data['phone'],
        password=form.cleaned_data['password'], first_name=first, last_name=last,
        avatar=check_upload(request.FILES.get('avatar')))
    return Response({'token': Token.objects.create(user=user).key, 'user': profile(user, request)}, status=201)


@api_view(['POST'])
def logout(request):
    Token.objects.filter(user=request.user).delete()
    Device.objects.filter(user=request.user).delete()  # every phone is signed out, so none gets notifications
    return Response(status=204)


@api_view(['POST'])
def device(request):
    """The phone says where notifications for this account go, and in which language."""
    token = str(request.data.get('token') or '').strip()
    if token and len(token) <= 512:
        Device.objects.update_or_create(token=token, defaults={
            'user': request.user, 'language': 'bn' if request.data.get('language') == 'bn' else 'en'})
    return Response(status=204)


@api_view(['POST'])
@throttle('login')
def delete_me(request):
    delete_account(request.user, request.data.get('proof'))
    return Response(status=204)


@api_view(['POST'])
@throttle('login')
def change_password(request):
    user = request.user
    if user.has_usable_password() and not user.check_password(str(request.data.get('current_password', ''))):
        raise ValidationError({'detail': 'The current password is wrong.'})
    new_password(user, _good_password(request.data.get('new_password'), user))
    return Response({'token': Token.objects.create(user=user).key})


@api_view(['GET', 'PATCH'])
def me(request):
    user = request.user
    if request.method == 'PATCH':
        data = request.data
        if 'full_name' in data:
            user.first_name, _, user.last_name = str(data['full_name']).strip().partition(' ')
        if 'email' in data:
            email = str(data['email'] or '').strip().lower()
            try:
                if email:
                    validate_email(email)
            except DjangoValidationError:
                raise ValidationError({'detail': 'Enter a valid email address.'})
            if email and CustomUser.objects.filter(email__iexact=email).exclude(pk=user.pk).exists():
                raise ValidationError({'detail': 'Another account uses this email.'})
            if email != (user.email or '').lower() and (is_admin_email(email) or is_admin_email(user.email)):
                raise ValidationError({'detail': 'This email cannot be used or changed here.'})
            if email != (user.email or '').lower():
                user.is_verified = False
            user.email = email or None
        if 'phone' in data:
            phone = str(data['phone'] or '').strip()
            if phone and phone != user.phone:
                phone = clean_number(phone)
                if not phone:
                    raise ValidationError({'detail': BAD_PHONE})
            if phone and CustomUser.objects.filter(phone__in=phone_variants(phone)).exclude(pk=user.pk).exists():
                raise ValidationError({'detail': 'Another account uses this phone number.'})
            user.phone = phone or None
        if not user.email and not user.phone:
            raise ValidationError({'detail': NEED_ONE})
        missing = missing_contact(user, user.phone, user.email) if {'phone', 'email'} & set(data) else []
        if missing:
            raise ValidationError({'detail': missing[0][1]})
        if data.get('avatar'):
            user.avatar = check_upload(request.FILES.get('avatar'))
        elif 'avatar' in data:
            user.avatar = None
        user.address = str(data.get('address', user.address or ''))
        user.city = str(data.get('city', user.city))[:100] or 'Rajshahi'
        for choice in ('reminders_on', 'research_ok'):
            if choice in data:
                setattr(user, choice, is_yes(data[choice]))
        user.save()
    return Response(profile(user, request))


@api_view(['GET', 'POST'])
def pets(request):
    if request.method == 'POST':
        form = s.PetSerializer(data=request.data, context={'request': request})
        form.is_valid(raise_exception=True)
        form.save(owner=request.user)
        return Response(form.data, status=201)
    return Response(many(s.PetSerializer, Pet.objects.filter(owner=request.user).order_by('-created_at'), request))


@api_view(['PATCH', 'DELETE'])
def pet_detail(request, pk):
    pet = get_object_or_404(Pet, pk=pk, owner=request.user)
    if request.method == 'DELETE':
        pet.delete()
        return Response(status=204)
    form = s.PetSerializer(pet, data=request.data, partial=True, context={'request': request})
    form.is_valid(raise_exception=True)
    form.save()
    return Response(form.data)


@api_view(['GET', 'POST'])
def vaccines(request):
    if request.method == 'POST':
        pet = get_object_or_404(Pet, pk=request.data.get('pet') or 0, owner=request.user)
        return Response(s.VaccineSerializer(add_vaccine(request.data, user=request.user, pet=pet)).data, status=201)
    return Response({'common': Vaccine.COMMON,
                     'results': many(s.VaccineSerializer, Vaccine.objects.filter(user=request.user), request)})


@api_view(['DELETE'])
def vaccine_detail(request, pk):
    get_object_or_404(Vaccine, pk=pk, user=request.user, by_clinic=False).delete()
    return Response(status=204)


# --- Booking -----------------------------------------------------------------

def _signed_in(request):
    return request.user if request.user.is_authenticated else None


@api_view(['GET'])
def my_appointments(request):
    return Response(many(s.AppointmentSerializer, booking.visits_of(request.user), request))


@api_view(['POST'])
@permission_classes([AllowAny])
@throttle('submit')
def book(request):
    data = request.data
    user = _signed_in(request)
    fields = {
        'owner_name': 150, 'owner_phone': 20, 'owner_email': 254, 'owner_address': 255, 'pet_name': 100,
        'pet_species': 50, 'pet_breed': 100, 'pet_age': 50, 'service_type': 150, 'symptoms': 3000,
    }
    details = {key: str(data.get(key) or '').strip()[:limit] for key, limit in fields.items()}
    for key, label in (('pet_name', "your pet's name"), ('symptoms', 'the reason for the visit')):
        if not details[key]:
            raise ValidationError({'detail': f'Please enter {label}.'})
    details['breed_type'] = booking.breed_type(data.get('breed_type'))
    pet = Pet.objects.filter(pk=data.get('pet_id') or 0, owner=user).first() if user else None
    appointment = booking.book(
        day=_day(data.get('date')), time_text=str(data.get('time', '')), details=details, user=user, pet=pet,
        payment_method=data.get('payment_method') or 'COD', transaction_id=str(data.get('transaction_id') or ''),
        source='APP')
    return Response(s.AppointmentSerializer(appointment).data, status=201)


@api_view(['POST'])
def appointment_action(request, booking_id, action):
    appointment = get_object_or_404(Appointment, booking_id=booking_id, user=request.user)
    if action == 'cancel':
        booking.cancel(appointment, str(request.data.get('reason', '')))
    elif action == 'reschedule':
        booking.reschedule(appointment, _day(request.data.get('date')), str(request.data.get('time', '')))
    elif action in ('accept', 'decline'):
        appointment = booking.answer_offer(appointment, action == 'accept')
    else:
        resubmit_payment(appointment, request.data.get('payment_method'), str(request.data.get('transaction_id', '')))
    return Response(s.AppointmentSerializer(appointment).data)


# --- Orders ------------------------------------------------------------------

def _items(raw):
    """[{product_id, quantity}] -> {id: quantity}. Multipart requests send it as a JSON string."""
    try:
        rows = json.loads(raw) if isinstance(raw, str) else (raw or [])
        items = {}
        for row in rows:
            product_id = int(row['product_id'])
            items[product_id] = items.get(product_id, 0) + int(row['quantity'])
        return items
    except (ValueError, KeyError, TypeError):
        raise ValidationError({'detail': 'The cart could not be read. Please try again.'})


@api_view(['POST'])
@permission_classes([AllowAny])
def quote(request):
    items = _items(request.data.get('items'))
    products = {p.id: p for p in Product.objects.filter(id__in=items, is_active=True).select_related('category')}
    pairs = [(products[pid], qty) for pid, qty in items.items() if pid in products and qty > 0]
    coupon_error = ''
    try:
        result = build_quote(pairs, str(request.data.get('coupon_code') or ''))
    except PricingError as error:
        coupon_error = str(error)
        result = build_quote(pairs)
    return Response({
        'lines': [{'product_id': line['product'].id, 'price': line['price'], 'quantity': line['quantity'],
                   'total': line['total'], 'stock': line['product'].stock_quantity} for line in result.lines],
        'missing': [pid for pid in items if pid not in products],
        'subtotal': result.subtotal, 'discount': result.discount, 'delivery_fee': result.delivery_fee,
        'total': result.total, 'coupon_code': result.coupon_code, 'coupon_error': coupon_error,
        'needs_prescription': result.needs_prescription,
    })


@api_view(['GET'])
def my_orders(request):
    return Response(many(s.OrderSerializer, Order.objects.filter(user=request.user).prefetch_related('items'), request))


@api_view(['POST'])
@permission_classes([AllowAny])
@throttle('submit')
def create_order(request):
    data = request.data
    limits = {'full_name': 150, 'email': 254, 'phone': 20, 'shipping_address': 1000, 'city': 100, 'order_notes': 1000}
    customer = {key: str(data.get(key) or '').strip()[:limit] for key, limit in limits.items()}
    for key, label in (('full_name', 'your name'), ('phone', 'your phone number'),
                       ('shipping_address', 'the delivery address')):
        if not customer[key]:
            raise ValidationError({'detail': f'Please enter {label}.'})
    customer['city'] = customer['city'] or 'Rajshahi'
    try:
        expected = Decimal(str(data['expected_total'])) if data.get('expected_total') else None
    except InvalidOperation:
        expected = None
    order = place_order(
        items=_items(data.get('items')), customer=customer, payment_method=str(data.get('payment_method') or ''),
        transaction_id=str(data.get('transaction_id') or ''), coupon_code=str(data.get('coupon_code') or ''),
        prescription=request.FILES.get('prescription'), payment_proof=request.FILES.get('payment_proof'),
        user=_signed_in(request), source='APP', expected_total=expected)
    return Response(s.OrderSerializer(order).data, status=201)


@api_view(['POST'])
def order_payment(request, order_number):
    order = get_object_or_404(Order, order_number=order_number, user=request.user)
    resubmit_payment(order, request.data.get('payment_method'), str(request.data.get('transaction_id', '')),
                     request.FILES.get('payment_proof'))
    return Response(s.OrderSerializer(order).data)


@api_view(['POST'])
@permission_classes([AllowAny])
@throttle('lookup')
def track(request):
    """Guests check an order or visit with its reference and the phone number or email they used."""
    reference = str(request.data.get('reference', '')).strip().upper()
    contact = str(request.data.get('phone', '')).strip()
    if not contact:
        return Response({'message': 'Enter the phone number or email you used.'}, status=400)
    phones = phone_variants(contact)
    order = Order.objects.filter(Q(phone__in=phones) | Q(email__iexact=contact), order_number=reference).first()
    if order:
        return Response({'order': s.OrderSerializer(order).data})
    visit = Appointment.objects.filter(
        Q(owner_phone__in=phones) | Q(owner_email__iexact=contact), booking_id=reference).first()
    if visit:
        return Response({'appointment': s.AppointmentSerializer(visit).data})
    return Response({'message': 'Nothing matches this reference and phone number or email.'}, status=404)


# --- Community and results ----------------------------------------------------

@api_view(['GET', 'POST'])
@permission_classes([AllowAny])
@throttle('community')
def community(request):
    """Reviews from pet owners. Anyone can read them; writing one needs an account."""
    user = _signed_in(request)
    if request.method == 'POST':
        if not user:
            return Response({'message': 'Please log in to write a review.'}, status=401)
        review = add_review(user, request.data, request.FILES.get('photo'))
        review = Review.objects.for_reader(user).get(pk=review.pk)
        return Response(s.ReviewSerializer(review, context={'request': request}).data, status=201)
    public = Review.objects.public()
    waiting = Review.objects.for_reader(user).filter(user=user).exclude(status='APPROVED') if user else []
    return Response({
        'summary': public.summary(),
        'reviews': many(s.ReviewSerializer, public.for_reader(user)[:100], request),
        'mine': many(s.ReviewSerializer, waiting, request),
    })


@api_view(['POST'])
@throttle('community')
def review_like(request, pk):
    review = get_object_or_404(Review.objects.public(), pk=pk)
    liked = toggle_like(request.user, review)
    return Response({'liked': liked, 'like_count': review.likes.count()})


@api_view(['DELETE'])
def review_delete(request, pk):
    get_object_or_404(Review, pk=pk, user=request.user).delete()
    return Response(status=204)


@api_view(['GET'])
@permission_classes([AllowAny])
def results(request):
    if not ClinicInfo.current().show_results:
        return Response({'message': 'The clinic is not sharing its results right now.'}, status=404)
    return Response(clinic_results(str(request.query_params.get('month', ''))))
