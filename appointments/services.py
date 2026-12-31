"""Booking rules shared by the website and the app."""
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_date

from core.models import ClinicInfo

from .models import KIND_CHOICES, Appointment, ClosedDate, DoctorSchedule, Service

SURGERY_MINUTES = 120


class BookingError(Exception):
    """A message that is safe to show to the customer."""


def local_now():
    return timezone.localtime().replace(tzinfo=None)


def closed_reason(day, kind='VISIT'):
    closed = ClosedDate.objects.filter(date=day).first()
    if closed:
        return closed.reason or 'The chamber is closed on this day.'
    return 'No surgery on this day.' if kind == 'SURGERY' else 'The chamber is closed on this day.'


def active_services():
    """What people can book right now. Staff can switch visits or surgery off."""
    clinic = ClinicInfo.current()
    kinds = [k for k, on in (('VISIT', clinic.booking_open), ('SURGERY', clinic.surgery_booking_open)) if on]
    return Service.objects.filter(is_active=True, kind__in=kinds)


def _busiest(start, end, bookings):
    """The most bookings that run at the same moment inside the window."""
    inside = [b for b in bookings if b.starts < end and b.ends > start]
    moments = [start, *[b.starts for b in inside if b.starts > start]]
    return max(sum(b.starts <= m < b.ends for b in inside) for m in moments)


def get_slots(day, ignore=None, kind='VISIT', minutes=None):
    """
    Start times for a visit or a surgery. There is one doctor, so a surgery blocks every visit
    during it, and a visit blocks surgery.
    """
    schedule = DoctorSchedule.objects.filter(day_of_week=day.weekday(), kind=kind, is_available=True).first()
    if not schedule or ClosedDate.objects.filter(date=day).exists():
        return []
    booked = Appointment.objects.filter(appointment_date=day, status__in=Appointment.ACTIVE_STATUSES)
    if ignore:
        booked = booked.exclude(pk=ignore.pk)
    booked = list(booked)
    same, other = [b for b in booked if b.kind == kind], [b for b in booked if b.kind != kind]

    now = local_now()
    step = timedelta(minutes=max(5, schedule.slot_duration_minutes))
    length = timedelta(minutes=minutes) if minutes else timedelta(minutes=SURGERY_MINUTES) if kind == 'SURGERY' else step
    current = datetime.combine(day, schedule.start_time)
    end = datetime.combine(day, schedule.end_time)
    slots = []
    while current + length <= end:
        until = current + length
        slots.append({
            'time': current.strftime('%H:%M'),
            'display': current.strftime('%I:%M %p'),
            'is_available': current > now and _busiest(current, until, same) < max(1, schedule.max_patients_per_slot)
            and not _busiest(current, until, other),
        })
        current += step
    return slots


def slots_for(day, service_name='', visit=None):
    """The times to offer for one service, or to move a visit to, with a message when there are none."""
    if visit:
        slots = get_slots(day, visit, visit.kind, visit.duration_minutes)
        return slots, '' if slots else closed_reason(day, visit.kind)
    services = active_services()
    service = services.filter(name=service_name).first() if service_name else None
    if not service and not services.filter(kind='VISIT').exists():
        return [], 'Online booking is paused. Please call the clinic.'
    kind = service.kind if service else 'VISIT'
    if day < local_now().date():
        return [], 'Please choose today or a future date.'
    slots = get_slots(day, kind=kind, minutes=service.minutes if service else None)
    return slots, '' if slots else closed_reason(day, kind)


def next_free_slot(days=14):
    if not ClinicInfo.current().booking_open:
        return None
    today = local_now().date()
    for offset in range(days):
        day = today + timedelta(days=offset)
        for slot in get_slots(day):
            if slot['is_available']:
                return {'date': day, **slot}
    return None


def is_open_now():
    now = local_now()
    if ClosedDate.objects.filter(date=now.date()).exists():
        return False
    schedule = DoctorSchedule.objects.filter(day_of_week=now.weekday(), kind='VISIT', is_available=True).first()
    return bool(schedule and schedule.start_time <= now.time() < schedule.end_time)


def _reserve(day, time_text, kind, minutes, ignore=None):
    """Check the slot while holding the day's schedule rows, so nobody can double-book it."""
    today = local_now().date()
    days_ahead = ClinicInfo.current().booking_days_ahead
    if not day or day < today:
        raise BookingError('Please choose today or a future date.')
    if day > today + timedelta(days=days_ahead):
        raise BookingError(f'Bookings open up to {days_ahead} days ahead.')
    list(DoctorSchedule.objects.select_for_update().filter(day_of_week=day.weekday()).order_by('id'))
    slot = next((s for s in get_slots(day, ignore, kind, minutes) if s['time'] == time_text), None)
    if not slot:
        raise BookingError(closed_reason(day, kind) if not get_slots(day, ignore, kind, minutes)
                           else 'Please choose one of the available times.')
    if not slot['is_available']:
        raise BookingError('Sorry, this time was just taken. Please choose another.')
    return datetime.strptime(time_text, '%H:%M').time()


def _visit_minutes(day):
    schedule = DoctorSchedule.objects.filter(day_of_week=day.weekday(), kind='VISIT').first()
    return schedule.slot_duration_minutes if schedule else 20


@transaction.atomic
def book(*, day, time_text, details, user=None, pet=None, payment_method='COD', transaction_id='', source='WEB'):
    from shop.services import check_payment
    clinic = ClinicInfo.current()
    service = active_services().filter(name=details.get('service_type') or '').first()
    if not service:
        raise BookingError('Please choose a service.')
    if user:  # what the owner left empty is already in the account
        details['owner_name'] = details.get('owner_name') or user.get_full_name()
        details['owner_phone'] = details.get('owner_phone') or user.phone or ''
        details['owner_email'] = details.get('owner_email') or user.email
    if clinic.contact_required and not (details.get('owner_phone') or details.get('owner_email')):
        raise BookingError('Please enter a phone number or email, so the clinic can reach you.')
    fee = service.fee if service.fee is not None else clinic.consultation_fee if service.kind == 'VISIT' else 0
    # When the clinic has not set a price yet there is nothing to pay in advance.
    method, trx, payment_status = check_payment(payment_method or 'COD', transaction_id) if fee else ('COD', '', 'UNPAID')
    at = _reserve(day, time_text, service.kind, service.minutes)
    minutes = service.minutes or (SURGERY_MINUTES if service.kind == 'SURGERY' else _visit_minutes(day))
    return Appointment.objects.create(
        user=user, pet=pet, kind=service.kind, duration_minutes=minutes, appointment_date=day, appointment_time=at,
        payment_method=method, transaction_id=trx, payment_status=payment_status, source=source,
        consultation_fee=fee, **details)


@transaction.atomic
def reschedule(appointment, day, time_text):
    if not appointment.can_change:
        raise BookingError('This visit can no longer be moved. Please call the clinic.')
    at = _reserve(day, time_text, appointment.kind, appointment.duration_minutes, ignore=appointment)
    appointment.appointment_date, appointment.appointment_time = day, at
    appointment.status = 'PENDING'
    appointment.save(update_fields=['appointment_date', 'appointment_time', 'status', 'updated_at'])
    return appointment


def cancel(appointment, reason=''):
    if not appointment.can_change:
        raise BookingError('This visit can no longer be cancelled here. Please call the clinic.')
    appointment.status = 'CANCELLED'
    appointment.cancel_reason = reason[:255]
    appointment.save(update_fields=['status', 'cancel_reason', 'updated_at'])
    return appointment


# --- Staff -------------------------------------------------------------------

_STAFF_TEXT = {
    'owner_name': 150, 'owner_phone': 20, 'owner_email': 254, 'owner_address': 255, 'pet_name': 100,
    'pet_species': 50, 'pet_breed': 100, 'pet_age': 50, 'service_type': 150, 'symptoms': 3000,
    'diagnosis': 120, 'doctor_advice': 5000, 'prescribed_medicines': 5000, 'cancel_reason': 255,
}


@transaction.atomic
def staff_save(data, staff, visit=None):
    """
    Add a patient or change a booking from either admin panel. Staff may use any day and time,
    also outside the hours people can book. Only the given fields change.
    """
    from shop.payments import set_payment
    isnew = visit is None
    if isnew:
        visit = Appointment(source='CLINIC', status='COMPLETED', consultation_fee=0, pet_species='Dog')
    for key, limit in _STAFF_TEXT.items():
        if key in data:
            setattr(visit, key, str(data[key] or '').strip()[:limit])
    if visit.diagnosis:
        # "fever" and "Fever" are the same disease in the results.
        same = Appointment.objects.filter(diagnosis__iexact=visit.diagnosis).values_list('diagnosis', flat=True).first()
        visit.diagnosis = same or visit.diagnosis[:1].upper() + visit.diagnosis[1:]
    if isnew or 'service_type' in data:
        if not visit.service_type:
            raise BookingError('Please choose a service.')
        service = Service.objects.filter(name=visit.service_type).first()
        visit.kind = data.get('kind') or (service.kind if service else visit.kind)
        if isnew:
            visit.duration_minutes = (service and service.minutes) or (SURGERY_MINUTES if visit.kind == 'SURGERY' else 20)
    if visit.kind not in dict(KIND_CHOICES):
        raise BookingError('Choose a visit or a surgery.')
    visit.pet_name = visit.pet_name or 'Pet'
    try:
        if data.get('date') or isnew:
            visit.appointment_date = parse_date(str(data.get('date') or local_now().date()))
        if data.get('time') or isnew:
            visit.appointment_time = datetime.strptime(str(data.get('time') or local_now().strftime('%H:%M'))[:5], '%H:%M').time()
        if data.get('duration_minutes'):
            visit.duration_minutes = min(720, max(5, int(data['duration_minutes'])))
        if str(data.get('fee', '')).strip():
            visit.consultation_fee = max(Decimal(0), Decimal(str(data['fee'])))
        if not visit.appointment_date or visit.consultation_fee >= 1000000:
            raise ValueError
    except (ValueError, InvalidOperation):
        raise BookingError('Please check the date, time, minutes and fee.')
    if data.get('status'):
        if data['status'] not in dict(Appointment.STATUS_CHOICES):
            raise BookingError('Unknown visit status.')
        visit.status = data['status']
    visit.save()
    if data.get('payment_status') and data['payment_status'] != visit.payment_status:
        set_payment(visit, data['payment_status'], staff)
        visit.save()
    return visit


def overlapping(visit):
    """Other bookings at the same time as this one, so staff can be warned."""
    if visit.status not in Appointment.ACTIVE_STATUSES:
        return []
    others = Appointment.objects.filter(
        appointment_date=visit.appointment_date, status__in=Appointment.ACTIVE_STATUSES).exclude(pk=visit.pk)
    return [o for o in others if o.starts < visit.ends and o.ends > visit.starts
            and 'SURGERY' in (o.kind, visit.kind)]


def overlap_warning(visit):
    clash = overlapping(visit)
    return f'Saved, but it overlaps with {", ".join(o.booking_id for o in clash)} on the same day.' if clash else ''


COMMON_DIAGNOSES = [
    'Vaccination', 'Deworming', 'Fever', 'Diarrhoea', 'Vomiting', 'Skin infection', 'Mange', 'Ear infection',
    'Eye infection', 'Wound', 'Fracture', 'Parvovirus', 'Distemper', 'Cat flu', 'Feline panleukopenia', 'Ringworm',
    'Ticks and fleas', 'Urinary problem', 'Tumour', 'Dental disease', 'Poisoning', 'Pregnancy check',
]


def diagnosis_choices():
    used = Appointment.objects.exclude(diagnosis='').values_list('diagnosis', flat=True).distinct()[:300]
    return sorted({*used, *COMMON_DIAGNOSES}, key=str.lower)
