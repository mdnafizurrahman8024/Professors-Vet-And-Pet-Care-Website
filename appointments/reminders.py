"""Vaccines, and the reminders owners get about them, about tomorrow's booking and about the next visit."""
import logging
from datetime import timedelta

from django.conf import settings
from django.db.models import Q
from django.utils.dateparse import parse_date

from core.bangla import DAYS, MONTHS, clock, digits, to_bangla
from core.models import ClinicInfo
from inbox.services import tell_customer

from .models import Appointment, Vaccine
from .services import BookingError, local_now

log = logging.getLogger(__name__)
VACCINE_DAYS = 7  # how long before a vaccine is due
VISIT_DAYS = 2
SEND_FROM_HOUR = 8


def _date(data, key):
    text = str(data.get(key) or '').strip()
    try:
        day = parse_date(text) if text else None
    except ValueError:
        day = None
    if text and not day:
        raise BookingError('Please choose a valid date.')
    return day


def add_vaccine(data, *, user=None, pet=None, visit=None):
    """Staff add it on the visit page. Without a visit it is an owner writing down what the pet got before."""
    name = str(data.get('name') or '').strip()[:100]
    given_on, next_due = _date(data, 'given_on'), _date(data, 'next_due')
    if not name:
        raise BookingError('Please write which vaccine it was.')
    if visit:
        user, pet = visit.user, visit.pet
        given_on = given_on or visit.appointment_date
    if not given_on and not next_due:
        raise BookingError('Please add the day it was given or the next date.')
    if given_on and given_on > local_now().date():
        raise BookingError('The day it was given cannot be in the future.')
    if given_on and next_due and next_due <= given_on:
        raise BookingError('The next date must be after the day it was given.')
    return Vaccine.objects.create(
        user=user, pet=pet, visit=visit, pet_name=(pet.name if pet else visit.pet_name), name=name,
        given_on=given_on, next_due=next_due, by_clinic=visit is not None)


def _day(day):
    return f'{day:%A}, {day.day} {day:%B}'


def _day_bn(day):
    return f'{DAYS[day.weekday()]}, {digits(day.day)} {MONTHS[day.month - 1]}'


def _wants(user):
    return user is None or (user.is_active and user.reminders_on)


def _visits_tomorrow(today):
    for visit in Appointment.objects.filter(
            status='CONFIRMED', appointment_date=today + timedelta(days=1)).exclude(source='CLINIC').select_related('user'):
        if visit.reminded_visit == visit.appointment_date:
            continue
        at = visit.appointment_time
        what, what_bn = ('surgery', 'সার্জারি') if visit.kind == 'SURGERY' else ('visit', 'ভিজিট')
        yield (visit, 'reminded_visit', visit.appointment_date, visit,
               f"{visit.pet_name}'s {what} is tomorrow, {_day(visit.appointment_date)} at {at:%I:%M %p}.",
               f'{visit.pet_name}-এর {what_bn} আগামীকাল, {_day_bn(visit.appointment_date)}, {clock(at.hour, at.minute)}।')


def follow_ups(today, days):
    """Next visits the doctor asked for that nobody has booked yet."""
    due = Appointment.objects.filter(
        status='COMPLETED', follow_up_date__range=(today, today + timedelta(days=days))).select_related('user').order_by('follow_up_date')
    coming = Appointment.objects.filter(status__in=Appointment.ACTIVE_STATUSES, appointment_date__gte=today)
    booked = {(who, pet.lower()) for user_id, phone, pet in coming.values_list('user_id', 'owner_phone', 'pet_name')
              for who in (user_id, phone) if who}
    return [v for v in due if not {(v.user_id, v.pet_name.lower()), (v.owner_phone, v.pet_name.lower())} & booked]


def vaccines_due(today, days):
    """The newest record of each vaccine only: a later dose replaces the older date."""
    due = Vaccine.objects.filter(next_due__range=(today, today + timedelta(days=days))).select_related('user', 'visit').order_by('next_due')
    found = []
    for v in due:
        same = Q(pet_id=v.pet_id) if v.pet_id else Q(visit_id=v.visit_id)
        if not Vaccine.objects.filter(same, name__iexact=v.name, given_on__gt=v.given_on or v.created_at.date()).exists():
            found.append(v)
    return found


def _follow_ups(today):
    for visit in follow_ups(today, VISIT_DAYS):
        day = visit.follow_up_date
        if visit.reminded_follow_up != day:
            yield (visit, 'reminded_follow_up', day, visit,
                   f'The doctor asked to see {visit.pet_name} again on {_day(day)}. Please book a time.',
                   f'ডাক্তার {visit.pet_name}-কে {_day_bn(day)} আবার দেখতে চেয়েছেন। একটি সময় বুক করুন।')


def _vaccines(today):
    for v in vaccines_due(today, VACCINE_DAYS):
        if v.reminded_for != v.next_due:
            yield (v, 'reminded_for', v.next_due, v.visit,
                   f'{v.pet_name} is due for {v.name} on {_day(v.next_due)}. Please book a time.',
                   f'{v.pet_name}-এর {to_bangla(v.name)} দেওয়ার তারিখ {_day_bn(v.next_due)}। একটি সময় বুক করুন।')


def send_reminders(today=None):
    """Returns how many were sent. Every reminder is sent once; a changed date is reminded again."""
    today = today or local_now().date()
    sent = 0
    for item, field, day, visit, text, text_bn in [*_visits_tomorrow(today), *_follow_ups(today), *_vaccines(today)]:
        # Only one server process can move the date, so nobody gets the same reminder twice.
        changed = type(item).objects.filter(pk=item.pk).exclude(**{field: day}).update(**{field: day})
        if changed and _wants(item.user) and (item.user_id or (visit and visit.owner_email)):
            tell_customer('REMINDER', text, text_bn, visit=visit, user=item.user)
            sent += 1
    return sent


_checked_on = None


def run_once_a_day():
    """Free hosting has no timer, so the first visitor of the day after eight starts the reminders."""
    global _checked_on
    now = local_now()
    if not settings.DAILY_REMINDERS or now.hour < SEND_FROM_HOUR or _checked_on == now.date():
        return
    _checked_on = now.date()
    try:
        clinic = ClinicInfo.current()
        mine = clinic.reminders_on and ClinicInfo.objects.filter(pk=clinic.pk).filter(
            Q(reminders_sent_on=None) | Q(reminders_sent_on__lt=now.date())).update(reminders_sent_on=now.date())
        if mine:
            send_reminders(now.date())
    except Exception:  # a page must open even when this fails
        log.exception('The reminders could not be sent')


def due_soon(days=14):
    """For the clinic: whom to call. People without an account cannot be reminded by the app."""
    today = local_now().date()
    rows = [{'day': v.follow_up_date, 'pet_name': v.pet_name, 'what': 'Next visit', 'name': v.owner_name, 'phone': v.owner_phone,
             'visit': v.pk, 'told': v.reminded_follow_up == v.follow_up_date} for v in follow_ups(today, days)]
    for v in vaccines_due(today, days):
        owner = v.user
        rows.append({'day': v.next_due, 'pet_name': v.pet_name, 'what': v.name, 'visit': v.visit_id,
                     'name': str(owner) if owner else v.visit.owner_name, 'phone': (owner and owner.phone) or (v.visit.owner_phone if v.visit else ''),
                     'told': v.reminded_for == v.next_due})
    return sorted(rows, key=lambda row: row['day'])
