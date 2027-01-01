"""Booking rules shared by the website and the app."""
from collections import namedtuple
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.dateparse import parse_date

from accounts.backends import clean_number, phone_variants
from accounts.forms import BAD_PHONE
from accounts.models import CustomUser, Pet
from core.bangla import DAYS, MONTHS, clock, digits
from core.models import ClinicInfo
from inbox.services import tell_clinic, tell_customer

from .models import KIND_CHOICES, Appointment, ClosedDate, DoctorSchedule, Service, Vaccine

SURGERY_MINUTES = 120
Held = namedtuple('Held', 'kind starts ends')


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


def _plan(first, last):
    """Hours, closed days and taken times from one day to another, in three questions to the database."""
    return (
        {(s.kind, s.day_of_week): s for s in DoctorSchedule.objects.filter(is_available=True)},
        set(ClosedDate.objects.filter(date__range=(first, last)).values_list('date', flat=True)),
        list(Appointment.objects.filter(status__in=Appointment.ACTIVE_STATUSES).filter(
            Q(appointment_date__range=(first, last)) | Q(offered_date__range=(first, last)))),
    )


def get_slots(day, ignore=None, kind='VISIT', minutes=None, plan=None):
    """
    Start times for a visit or a surgery. There is one doctor, so a surgery blocks every visit
    during it, and a visit blocks surgery.
    """
    schedules, closed, active = plan or _plan(day, day)
    schedule = schedules.get((kind, day.weekday()))
    if not schedule or day in closed:
        return []
    if ignore:
        active = [v for v in active if v.pk != ignore.pk]
    booked = [*[v for v in active if v.appointment_date == day], *_held(v for v in active if v.offered_date == day)]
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


def _held(visits):
    """Times the clinic offered and the owner has not answered yet. Nobody else can take them."""
    return [Held(v.kind, v.offer, v.offer + timedelta(minutes=v.duration_minutes)) for v in visits if v.offer]


def when(day, at):
    return f'{day:%A}, {day.day} {day:%B} at {at:%I:%M %p}'


def when_bn(day, at):
    return f'{DAYS[day.weekday()]}, {digits(day.day)} {MONTHS[day.month - 1]}, {clock(at.hour, at.minute)}'


def _name(visit):
    return 'surgery' if visit.kind == 'SURGERY' else 'visit'


def _name_bn(visit):
    return 'সার্জারি' if visit.kind == 'SURGERY' else 'ভিজিট'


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
    plan = _plan(today, today + timedelta(days=days))
    for offset in range(days):
        day = today + timedelta(days=offset)
        for slot in get_slots(day, plan=plan):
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
    if clinic.contact_required and not (clean_number(details.get('owner_phone')) or details.get('owner_email')):
        raise BookingError(BAD_PHONE if details.get('owner_phone') else 'Please enter a phone number or email, so the clinic can reach you.')
    fee = service.fee if service.fee is not None else clinic.consultation_fee if service.kind == 'VISIT' else 0
    # When the clinic has not set a price yet there is nothing to pay in advance.
    method, trx, payment_status = check_payment(payment_method or 'COD', transaction_id) if fee else ('COD', '', 'UNPAID')
    at = _reserve(day, time_text, service.kind, service.minutes)
    minutes = service.minutes or (SURGERY_MINUTES if service.kind == 'SURGERY' else _visit_minutes(day))
    visit = Appointment.objects.create(
        user=user, pet=pet, kind=service.kind, duration_minutes=minutes, appointment_date=day, appointment_time=at,
        payment_method=method, transaction_id=trx, payment_status=payment_status, source=source,
        consultation_fee=fee, **details)
    contact = ', '.join(x for x in (visit.owner_name, visit.owner_phone, visit.owner_email) if x) or 'No contact given'
    tell_clinic('BOOKING', f'New {_name(visit)} request: {visit.pet_name}, {when(day, at)}\n'
                f'{visit.service_type}. {contact}. {visit.booking_id}', visit=visit)
    if user:
        tell_customer(
            'BOOKING', f'We received your {_name(visit)} request for {visit.pet_name}, {when(day, at)}. The clinic will answer here.',
            f'{visit.pet_name}-এর {_name_bn(visit)} অনুরোধ পেয়েছি: {when_bn(day, at)}। ক্লিনিক এখানেই উত্তর দেবে।',
            visit=visit, email=False)
    return visit


@transaction.atomic
def reschedule(appointment, day, time_text):
    if not appointment.can_change:
        raise BookingError('This visit can no longer be moved. Please call the clinic.')
    at = _reserve(day, time_text, appointment.kind, appointment.duration_minutes, ignore=appointment)
    appointment.appointment_date, appointment.appointment_time = day, at
    appointment.status = 'PENDING'
    _clear_offer(appointment)
    appointment.save()
    tell_clinic('BOOKING', f'{appointment.pet_name}: the owner asks for {when(day, at)} instead\n{appointment.booking_id}',
                visit=appointment)
    return appointment


def cancel(appointment, reason=''):
    if not appointment.can_change:
        raise BookingError('This visit can no longer be cancelled here. Please call the clinic.')
    appointment.status = 'CANCELLED'
    appointment.cancel_reason = reason[:255]
    _clear_offer(appointment)
    appointment.save()
    tell_clinic('BOOKING', f'{appointment.pet_name}: the owner cancelled the {_name(appointment)} on '
                f'{when(appointment.appointment_date, appointment.appointment_time)}\n{reason[:255] or appointment.booking_id}',
                visit=appointment)
    return appointment


# --- The clinic's answer to a request ------------------------------------------

def _clear_offer(visit):
    visit.offered_date = visit.offered_time = None
    visit.offered_note = ''


def tell_accepted(visit):
    day, at = visit.appointment_date, visit.appointment_time
    tell_customer('BOOKING', f'Your {_name(visit)} for {visit.pet_name} is confirmed: {when(day, at)}.',
                  f'{visit.pet_name}-এর {_name_bn(visit)} নিশ্চিত হয়েছে: {when_bn(day, at)}।', visit=visit)


def _refused(visit):
    why = visit.cancel_reason
    tell_customer(
        'BOOKING', f'The clinic could not take the {_name(visit)} for {visit.pet_name}.' + (f' Reason: {why}' if why else ''),
        f'{visit.pet_name}-এর {_name_bn(visit)} ক্লিনিক নিতে পারছে না।' + (f' কারণ: {why}' if why else ''), visit=visit)


@transaction.atomic
def answer_request(pk, action, *, day=None, time_text='', note=''):
    """Staff accept a request, offer another time, or say no. The owner is told at once."""
    visit = Appointment.objects.select_for_update().filter(pk=pk).first()
    if not visit or visit.status not in ('PENDING', 'CONFIRMED'):
        raise BookingError('This booking was already finished or cancelled.')
    note = str(note or '').strip()[:500]
    if action == 'accept':
        if visit.status == 'CONFIRMED':
            raise BookingError('This booking is already confirmed.')
        visit.status = 'CONFIRMED'
        _clear_offer(visit)
        visit.save()
        tell_accepted(visit)
    elif action == 'offer':
        try:
            at = datetime.strptime(str(time_text)[:5], '%H:%M').time()
        except ValueError:
            at = None
        if not day or not at or datetime.combine(day, at) <= local_now():
            raise BookingError('Choose a day and time that is still to come.')
        if (day, at) == (visit.appointment_date, visit.appointment_time):
            raise BookingError('This is the time the owner asked for. Accept it instead.')
        visit.offered_date, visit.offered_time, visit.offered_note = day, at, note
        visit.save()
        tell_customer(
            'BOOKING', f'The clinic offers another time for {visit.pet_name}: {when(day, at)}.' + (f' {note}' if note else '')
            + ' Please accept it or choose another one.',
            f'{visit.pet_name}-এর জন্য ক্লিনিক অন্য সময় দিয়েছে: {when_bn(day, at)}।' + (f' {note}' if note else '')
            + ' সময়টি গ্রহণ করুন অথবা অন্য সময় বেছে নিন।', visit=visit)
    elif action == 'refuse':
        visit.status, visit.cancel_reason = 'CANCELLED', note[:255]
        _clear_offer(visit)
        visit.save()
        _refused(visit)
    else:
        raise BookingError('Unknown answer.')
    return visit


@transaction.atomic
def answer_offer(visit, accept):
    """The owner says yes or no to the time the clinic offered."""
    visit = Appointment.objects.select_for_update().get(pk=visit.pk)
    offer = visit.offer
    if not offer:
        raise BookingError('This time is no longer on offer. Please choose another time.')
    if accept:
        visit.appointment_date, visit.appointment_time, visit.status = offer.date(), offer.time(), 'CONFIRMED'
        _clear_offer(visit)
        if overlapping(visit):
            raise BookingError('Sorry, this time was just taken. Please choose another.')
        visit.save()
        tell_clinic('BOOKING', f'{visit.pet_name}: the owner accepted {when(offer.date(), offer.time())}\n{visit.booking_id}', visit=visit)
        tell_accepted(visit)
    else:
        _clear_offer(visit)
        visit.save()
        tell_clinic('BOOKING', f'{visit.pet_name}: the owner cannot come at {when(offer.date(), offer.time())}\n{visit.booking_id}', visit=visit)
    return visit


# --- Staff -------------------------------------------------------------------

_STAFF_TEXT = {
    'owner_name': 150, 'owner_phone': 20, 'owner_email': 254, 'owner_address': 255, 'pet_name': 100,
    'pet_species': 50, 'pet_breed': 100, 'pet_age': 50, 'service_type': 150, 'symptoms': 3000,
    'diagnosis': 120, 'doctor_advice': 5000, 'prescribed_medicines': 5000, 'cancel_reason': 255, 'tests': 5000,
}
_STAFF_CHOICES = {'pet_gender': Appointment.GENDER_CHOICES, 'vaccinated': Appointment.VACCINATED_CHOICES,
                  'outcome': Appointment.OUTCOME_CHOICES, 'breed_type': Pet.BREED_TYPES}


def breed_type(value):
    return value if value in dict(Pet.BREED_TYPES) else ''


def _measured(data, key, low, high):
    text = str(data[key] or '').strip()
    if not text:
        return None
    try:
        value = Decimal(text)
    except InvalidOperation:
        value = Decimal(-1)
    if not low <= value <= high:
        raise BookingError('Please check the weight.' if key == 'weight_kg' else 'Please check the temperature. It is in °C.')
    return value


@transaction.atomic
def staff_save(data, staff, visit=None):
    """
    Add a patient or change a booking from either admin panel. Staff may use any day and time,
    also outside the hours people can book. Only the given fields change.
    """
    from shop.payments import set_payment
    isnew = visit is None
    before = None if isnew else (visit.status, visit.appointment_date, visit.appointment_time)
    if isnew:
        visit = Appointment(source='CLINIC', status='COMPLETED', consultation_fee=0, pet_species='Dog')
    for key, limit in _STAFF_TEXT.items():
        if key in data:
            setattr(visit, key, str(data[key] or '').strip()[:limit])
    for key, choices in _STAFF_CHOICES.items():
        if key in data:
            setattr(visit, key, data[key] if data[key] in dict(choices) else '')
    if 'research_ok' in data:
        visit.research_ok = str(data['research_ok']).lower() in ('1', 'true', 'on')
    if 'weight_kg' in data:
        visit.weight_kg = _measured(data, 'weight_kg', Decimal('0.01'), 2000)
    if 'temperature_c' in data:
        visit.temperature_c = _measured(data, 'temperature_c', 25, 45)
    if 'follow_up_date' in data:
        try:
            visit.follow_up_date = parse_date(str(data['follow_up_date'] or ''))
        except ValueError:
            raise BookingError('Please check the next visit date.')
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
    if before and (visit.status not in ('PENDING', 'CONFIRMED') or before[1:] != (visit.appointment_date, visit.appointment_time)):
        _clear_offer(visit)
    if not visit.user_id and visit.owner_email:
        # The owner proved this address is theirs, so the visit belongs in that account.
        visit.user = CustomUser.objects.filter(email__iexact=visit.owner_email, is_verified=True, is_active=True).first()
    if not visit.user_id and data.get('link_account'):
        visit.user = account_with_phone(visit.owner_phone)
    visit.save()
    if visit.user_id:
        Vaccine.objects.filter(visit=visit, user=None).update(user=visit.user_id)
    if before:
        _tell_what_changed(visit, before)
    if data.get('payment_status') and data['payment_status'] != visit.payment_status:
        set_payment(visit, data['payment_status'], staff)
        visit.save()
    return visit


def account_with_phone(phone):
    """Nobody has proven that the number is theirs, so the clinic decides whether a visit goes into this account."""
    return CustomUser.objects.filter(phone__in=phone_variants(phone), is_active=True, is_staff=False).first() if phone else None


def visits_of(user):
    """Everything this person booked, and visits the clinic wrote down for the same confirmed email before there was an account."""
    if user.is_verified and user.email:
        older = list(Appointment.objects.filter(user=None, owner_email__iexact=user.email).values_list('pk', flat=True))
        if older:
            Appointment.objects.filter(pk__in=older, user=None).update(user=user)
            Vaccine.objects.filter(visit__in=older, user=None).update(user=user)
    return Appointment.objects.filter(user=user).prefetch_related('vaccines', 'prescriptions', 'updates')


def _tell_what_changed(visit, before):
    status, day, at = before
    moved = (day, at) != (visit.appointment_date, visit.appointment_time)
    if visit.status == 'CANCELLED' and status != 'CANCELLED':
        _refused(visit)
    elif visit.status == 'CONFIRMED' and (status == 'PENDING' or moved):
        tell_accepted(visit)
    elif visit.status == 'PENDING' and moved:
        day, at = visit.appointment_date, visit.appointment_time
        tell_customer('BOOKING', f'The clinic moved the {_name(visit)} for {visit.pet_name} to {when(day, at)}.',
                      f'{visit.pet_name}-এর {_name_bn(visit)} ক্লিনিক বদলে দিয়েছে: {when_bn(day, at)}।', visit=visit)
    elif visit.status == 'COMPLETED' and status != 'COMPLETED':
        tell_customer('BOOKING', f"The {_name(visit)} for {visit.pet_name} is complete. The doctor's advice is in your visits.",
                      f'{visit.pet_name}-এর {_name_bn(visit)} সম্পন্ন হয়েছে। ডাক্তারের পরামর্শ আপনার ভিজিটের তালিকায় আছে।', visit=visit)


def offer_warning(visit):
    """Staff may offer any time. Tell them when it is already taken."""
    if not visit.offer:
        return ''
    ends = visit.offer + timedelta(minutes=visit.duration_minutes)
    clash = [o for o in Appointment.objects.filter(
        appointment_date=visit.offered_date, status__in=Appointment.ACTIVE_STATUSES).exclude(pk=visit.pk)
        if o.starts < ends and o.ends > visit.offer and 'SURGERY' in (o.kind, visit.kind)]
    return f'Sent, but {clash[0].booking_id} is at that time.' if clash else ''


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
