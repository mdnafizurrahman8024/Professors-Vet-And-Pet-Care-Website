"""Vaccines, and the reminders owners get about them, about tomorrow's booking and about the next visit."""
import logging
from datetime import timedelta
from urllib.parse import quote

from django.conf import settings
from django.db.models import Q
from django.utils.dateparse import parse_date

from accounts.backends import phone_variants
from core.bangla import DAYS, MONTHS, clock, digits, to_bangla
from core.models import ClinicInfo
from inbox.mail import can_email
from inbox.services import tell_customer

from .models import Appointment, Vaccine
from .services import BookingError, local_now

log = logging.getLogger(__name__)
VACCINE_DAYS = 1  # the owner is told the day before a vaccine is due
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


def _way(user, visit):
    """
    How a reminder can reach the owner by itself: 'app', 'email', 'inbox' when it only waits in the account
    until they open it, or '' when the clinic has to call or write.
    """
    if user:
        if not user.is_active or not user.reminders_on:
            return ''
        return 'app' if (user.email and can_email()) or user.devices.exists() else 'inbox'
    return 'email' if visit and visit.owner_email and can_email() else ''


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
    due = list(due)
    later = {}
    same = Q(pet_id__in={v.pet_id for v in due if v.pet_id}) | Q(pet_id=None, visit_id__in={v.visit_id for v in due if not v.pet_id})
    for pet, visit, name, given in Vaccine.objects.filter(same, given_on__gt=today - timedelta(days=3650)).values_list(
            'pet_id', 'visit_id', 'name', 'given_on') if due else ():
        key = (pet, None if pet else visit, name.lower())
        later[key] = max(given, later.get(key, given))
    found = []
    for v in due:
        newest = later.get((v.pet_id, None if v.pet_id else v.visit_id, v.name.lower()))
        if not newest or newest <= (v.given_on or v.created_at.date()):
            found.append(v)
    return found


def _follow_up_words(visit):
    day = visit.follow_up_date
    return (f'The doctor asked to see {visit.pet_name} again on {_day(day)}. Please book a time.',
            f'ডাক্তার {visit.pet_name}-কে {_day_bn(day)} আবার দেখতে চেয়েছেন। একটি সময় বুক করুন।')


def _vaccine_words(v):
    return (f'{v.pet_name} is due for {v.name} on {_day(v.next_due)}. Please book a time.',
            f'{v.pet_name}-এর {to_bangla(v.name)} দেওয়ার তারিখ {_day_bn(v.next_due)}। একটি সময় বুক করুন।')


def _follow_ups(today):
    for visit in follow_ups(today, VISIT_DAYS):
        if visit.reminded_follow_up != visit.follow_up_date:
            yield (visit, 'reminded_follow_up', visit.follow_up_date, visit, *_follow_up_words(visit))


def _vaccines(today):
    for v in vaccines_due(today, VACCINE_DAYS):
        if v.reminded_for != v.next_due:
            yield (v, 'reminded_for', v.next_due, v.visit, *_vaccine_words(v))


def _mark(item, field, day):
    return type(item).objects.filter(pk=item.pk).filter(Q(**{field: None}) | ~Q(**{field: day})).update(**{field: day})


def send_reminders(today=None):
    """Returns how many were sent. Every reminder is sent once; a changed date is reminded again."""
    today = today or local_now().date()
    sent = 0
    for item, field, day, visit, text, text_bn in [*_visits_tomorrow(today), *_follow_ups(today), *_vaccines(today)]:
        # Nobody is marked as told when nothing can be sent. They stay on the clinic's own list.
        if not _way(item.user, visit):
            continue
        # Only one server process can move the date, so nobody gets the same reminder twice.
        if _mark(item, field, day):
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


def _due_row(item, kind, day, what, user, visit, told, words):
    way = _way(user, visit)
    left = (day - local_now().date()).days
    phone = (user and user.phone) or (visit.owner_phone if visit else '')
    text = f'{words[1]}\n\n{words[0]}\n\n{ClinicInfo.current().clinic_name}, {ClinicInfo.current().cell_number}'
    # wa.me wants the number with the country code and nothing else.
    number = ''.join(ch for ch in phone_variants(phone)[-1] if ch.isdigit()) if phone else ''
    return {'day': day, 'pet_name': item.pet_name, 'what': what, 'kind': kind, 'id': item.pk, 'visit': visit and visit.pk,
            'name': str(user) if user else visit.owner_name if visit else '', 'phone': phone, 'told': told, 'way': way,
            'call_now': not way and not told and left <= (VACCINE_DAYS if kind == 'vaccine' else VISIT_DAYS),
            'whatsapp': f'https://wa.me/{number}?text={quote(text)}' if number else '',
            'sms': f'sms:+{number}?&body={quote(text)}' if number else ''}


def due_soon(days=14):
    """Everything due, with how each owner is told. Where 'way' is empty the clinic calls or presses WhatsApp or SMS."""
    today = local_now().date()
    rows = [_due_row(v, 'visit', v.follow_up_date, 'Next visit', v.user, v, v.reminded_follow_up == v.follow_up_date,
                     _follow_up_words(v)) for v in follow_ups(today, days)]
    rows += [_due_row(v, 'vaccine', v.next_due, v.name, v.user, v.visit, v.reminded_for == v.next_due, _vaccine_words(v))
             for v in vaccines_due(today, days)]
    return sorted(rows, key=lambda row: row['day'])


def mark_told(kind, pk):
    """The clinic called or wrote to this owner itself."""
    model, field, date = (Vaccine, 'reminded_for', 'next_due') if kind == 'vaccine' else (
        Appointment, 'reminded_follow_up', 'follow_up_date')
    item = model.objects.filter(pk=pk).first()
    if item and getattr(item, date):
        _mark(item, field, getattr(item, date))
