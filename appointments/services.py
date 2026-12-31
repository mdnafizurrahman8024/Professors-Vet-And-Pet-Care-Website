"""Booking rules shared by the website and the app."""
from datetime import datetime, timedelta

from django.db import transaction
from django.utils import timezone

from core.models import ClinicInfo

from .models import Appointment, ClosedDate, DoctorSchedule

MAX_DAYS_AHEAD = 90


class BookingError(Exception):
    """A message that is safe to show to the customer."""


def local_now():
    return timezone.localtime().replace(tzinfo=None)


def closed_reason(day):
    closed = ClosedDate.objects.filter(date=day).first()
    if closed:
        return closed.reason or 'The chamber is closed on this day.'
    return ''


def get_slots(day, ignore=None):
    schedule = DoctorSchedule.objects.filter(day_of_week=day.weekday(), is_available=True).first()
    if not schedule or ClosedDate.objects.filter(date=day).exists():
        return []
    taken = {}
    booked = Appointment.objects.filter(appointment_date=day, status__in=Appointment.ACTIVE_STATUSES)
    if ignore:
        booked = booked.exclude(pk=ignore.pk)
    for t in booked.values_list('appointment_time', flat=True):
        taken[t.strftime('%H:%M')] = taken.get(t.strftime('%H:%M'), 0) + 1

    now = local_now()
    step = timedelta(minutes=max(5, schedule.slot_duration_minutes))
    current = datetime.combine(day, schedule.start_time)
    end = datetime.combine(day, schedule.end_time)
    slots = []
    while current + step <= end:
        key = current.strftime('%H:%M')
        slots.append({
            'time': key,
            'display': current.strftime('%I:%M %p'),
            'is_available': current > now and taken.get(key, 0) < max(1, schedule.max_patients_per_slot),
        })
        current += step
    return slots


def next_free_slot(days=14):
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
    schedule = DoctorSchedule.objects.filter(day_of_week=now.weekday(), is_available=True).first()
    return bool(schedule and schedule.start_time <= now.time() < schedule.end_time)


def _reserve(day, time_text, ignore=None):
    """Check the slot while holding the day's schedule row, so nobody can double-book it."""
    today = local_now().date()
    if not day or day < today:
        raise BookingError('Please choose today or a future date.')
    if day > today + timedelta(days=MAX_DAYS_AHEAD):
        raise BookingError(f'Bookings open up to {MAX_DAYS_AHEAD} days ahead.')
    list(DoctorSchedule.objects.select_for_update().filter(day_of_week=day.weekday()))
    slot = next((s for s in get_slots(day, ignore=ignore) if s['time'] == time_text), None)
    if not slot:
        raise BookingError(closed_reason(day) or 'Please choose one of the available times.')
    if not slot['is_available']:
        raise BookingError('Sorry, this time was just taken. Please choose another.')
    return datetime.strptime(time_text, '%H:%M').time()


@transaction.atomic
def book(*, day, time_text, details, user=None, pet=None, payment_method='COD', transaction_id='', source='WEB'):
    from shop.services import check_payment
    if details.get('service_type') not in dict(Appointment.SERVICE_CHOICES):
        raise BookingError('Please choose a service.')
    method, trx, payment_status = check_payment(payment_method or 'COD', transaction_id)
    at = _reserve(day, time_text)
    return Appointment.objects.create(
        user=user, pet=pet, appointment_date=day, appointment_time=at, payment_method=method,
        transaction_id=trx, payment_status=payment_status, source=source,
        consultation_fee=ClinicInfo.current().consultation_fee, **details)


@transaction.atomic
def reschedule(appointment, day, time_text):
    if not appointment.can_change:
        raise BookingError('This visit can no longer be moved. Please call the clinic.')
    at = _reserve(day, time_text, ignore=appointment)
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
