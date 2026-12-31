from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_POST

from accounts.models import Pet
from shop.models import PaymentMethod
from shop.pricing import PricingError

from . import services
from .models import Appointment


def _day(text):
    try:
        return parse_date(text or '')
    except ValueError:
        return None


def available_slots_api(request):
    day = _day(request.GET.get('date'))
    if not day:
        return JsonResponse({'error': 'Date parameter required'}, status=400)
    if day < services.local_now().date():
        return JsonResponse({'slots': [], 'message': 'Please choose today or a future date.'})
    slots = services.get_slots(day)
    return JsonResponse({
        'slots': slots, 'date': day.isoformat(),
        'message': '' if slots else (services.closed_reason(day) or 'The chamber is closed on this day.')})


def book_appointment_view(request):
    user = request.user if request.user.is_authenticated else None
    user_pets = Pet.objects.filter(owner=user) if user else Pet.objects.none()
    pet_id = request.GET.get('pet_id', '')
    initial_pet = user_pets.filter(id=pet_id).first() if pet_id.isdigit() else None

    if request.method == 'POST':
        details = {key: request.POST.get(key, '').strip() for key in (
            'owner_name', 'owner_phone', 'owner_email', 'owner_address', 'pet_name', 'pet_species',
            'pet_breed', 'pet_age', 'service_type', 'symptoms')}
        details['pet_species'] = details['pet_species'] or 'Dog'
        chosen = request.POST.get('pet_id', '')
        pet = user_pets.filter(id=chosen).first() if chosen.isdigit() else None
        details['pet_name'] = details['pet_name'] or (pet.name if pet else 'Pet')
        try:
            if not details['owner_name'] or not details['owner_phone']:
                raise services.BookingError('Please enter your name and phone number.')
            appointment = services.book(
                day=_day(request.POST.get('appointment_date')), time_text=request.POST.get('appointment_time', ''),
                details=details, user=user, pet=pet, payment_method=request.POST.get('payment_method') or 'COD',
                transaction_id=request.POST.get('transaction_id', ''))
        except (services.BookingError, PricingError) as error:
            messages.error(request, str(error))
        else:
            messages.success(request, f"Visit requested. Your reference is {appointment.booking_id}.")
            return redirect('appointment_success', booking_id=appointment.booking_id)

    today = services.local_now().date()
    free = services.next_free_slot()
    return render(request, 'appointments/book.html', {
        'user_pets': user_pets, 'initial_pet': initial_pet, 'form': request.POST,
        'prefill_service': request.POST.get('service_type') or request.GET.get('service', ''),
        'min_date': today.isoformat(),
        'max_date': (today + timedelta(days=services.MAX_DAYS_AHEAD)).isoformat(),
        'default_date': (free['date'] if free else today).isoformat(),
        'service_choices': Appointment.SERVICE_CHOICES,
        'payment_methods': PaymentMethod.objects.filter(is_active=True),
    })


def appointment_success_view(request, booking_id):
    appointment = get_object_or_404(Appointment, booking_id=booking_id)
    return render(request, 'appointments/success.html', {'appointment': appointment})


@login_required
@require_POST
def appointment_change_view(request, booking_id, action):
    appointment = get_object_or_404(Appointment, booking_id=booking_id, user=request.user)
    try:
        if action == 'cancel':
            services.cancel(appointment, request.POST.get('reason', ''))
            messages.success(request, 'The visit was cancelled.')
        else:
            services.reschedule(appointment, _day(request.POST.get('date')), request.POST.get('time', ''))
            messages.success(request, 'The visit was moved. The clinic will confirm the new time.')
    except services.BookingError as error:
        messages.error(request, str(error))
    return redirect('/accounts/dashboard/?tab=appointments')
