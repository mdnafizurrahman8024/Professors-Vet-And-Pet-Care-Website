from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_POST

from accounts.admin_access import is_clinic_admin
from accounts.models import Pet
from core.bangla import say
from core.models import ClinicInfo
from core.templatetags.clinic import t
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
    visit = None
    if request.user.is_authenticated and request.GET.get('visit'):
        visit = Appointment.objects.filter(user=request.user, booking_id=request.GET['visit']).first()
    slots, message = services.slots_for(day, request.GET.get('service', ''), visit)
    slots = [{**slot, 'display': say(slot['display'])} for slot in slots]
    return JsonResponse({'slots': slots, 'date': day.isoformat(), 'message': message})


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
        details['breed_type'] = services.breed_type(request.POST.get('breed_type'))
        chosen = request.POST.get('pet_id', '')
        pet = user_pets.filter(id=chosen).first() if chosen.isdigit() else None
        details['pet_name'] = details['pet_name'] or (pet.name if pet else 'Pet')
        try:
            appointment = services.book(
                day=_day(request.POST.get('appointment_date')), time_text=request.POST.get('appointment_time', ''),
                details=details, user=user, pet=pet, payment_method=request.POST.get('payment_method') or 'COD',
                transaction_id=request.POST.get('transaction_id', ''))
        except (services.BookingError, PricingError) as error:
            messages.error(request, str(error))
        else:
            messages.success(request, f"Visit requested. Your reference is {appointment.booking_id}.")
            request.session['bookings'] = [*request.session.get('bookings', []), appointment.booking_id][-20:]
            return redirect('appointment_success', booking_id=appointment.booking_id)

    today = services.local_now().date()
    free = services.next_free_slot()
    offered = list(services.active_services())
    wanted = request.POST.get('service_type') or request.GET.get('service', '')
    chosen = next((s for s in offered if wanted and wanted.lower() in s.name.lower()), None)
    kind = chosen.kind if chosen else 'SURGERY' if request.GET.get('kind') == 'surgery' else 'VISIT'
    if kind == 'VISIT' and not any(s.kind == 'VISIT' for s in offered) and offered:
        kind = 'SURGERY'
    # What was typed stays after a mistake; a new form starts with what the account knows.
    form = request.POST if request.method == 'POST' else {
        'owner_name': user.get_full_name() if user else '', 'owner_phone': getattr(user, 'phone', None) or '',
        'owner_email': getattr(user, 'email', None) or '', 'owner_address': getattr(user, 'address', None) or '',
        'pet_name': initial_pet.name if initial_pet else '', 'pet_species': initial_pet.species if initial_pet else '',
        'pet_breed': (initial_pet.breed or '') if initial_pet else '', 'breed_type': initial_pet.breed_type if initial_pet else ''}
    return render(request, 'appointments/book.html', {
        'user_pets': user_pets, 'initial_pet': initial_pet, 'form': form,
        'chosen': chosen, 'kind': kind, 'species': Pet.SPECIES_CHOICES, 'breed_types': Pet.BREED_TYPES,
        'min_date': today.isoformat(),
        'max_date': (today + timedelta(days=ClinicInfo.current().booking_days_ahead)).isoformat(),
        'default_date': request.POST.get('appointment_date') or (
            free['date'] if free and kind == 'VISIT' else today + timedelta(days=1)).isoformat(),
        'services': [s for s in offered if s.kind == kind], 'kinds': {s.kind for s in offered},
        'payment_methods': PaymentMethod.objects.filter(is_active=True),
    })


def appointment_success_view(request, booking_id):
    appointment = get_object_or_404(Appointment, booking_id=booking_id)
    # The page shows contact details, so only the person who booked can open it.
    if appointment.booking_id not in request.session.get('bookings', []) and not (
            request.user.is_authenticated and (appointment.user_id == request.user.pk or is_clinic_admin(request.user))):
        raise Http404
    return render(request, 'appointments/success.html', {'appointment': appointment})


@login_required
@require_POST
def appointment_change_view(request, booking_id, action):
    appointment = get_object_or_404(Appointment, booking_id=booking_id, user=request.user)
    try:
        if action == 'cancel':
            services.cancel(appointment, request.POST.get('reason', ''))
            messages.success(request, t('The booking was cancelled.', 'বুকিং বাতিল হয়েছে।'))
        elif action == 'reschedule':
            services.reschedule(appointment, _day(request.POST.get('date')), request.POST.get('time', ''))
            messages.success(request, t('The clinic will confirm the new time.', 'ক্লিনিক নতুন সময়টি নিশ্চিত করবে।'))
        else:
            services.answer_offer(appointment, action == 'accept')
            messages.success(request, t('The new time is confirmed.', 'নতুন সময় নিশ্চিত হয়েছে।') if action == 'accept' else t(
                'The clinic knows that time does not suit you.', 'সময়টি আপনার জন্য সুবিধার নয়, ক্লিনিককে জানানো হয়েছে।'))
    except services.BookingError as error:
        messages.error(request, str(error))
    return redirect('/accounts/dashboard/?tab=appointments')
