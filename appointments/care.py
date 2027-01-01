"""What the clinic writes down around a visit: vaccines, photos of the prescription, and how the pet recovers."""
import mimetypes

from django.core import signing
from django.db import transaction
from django.http import FileResponse, Http404
from django.urls import reverse
from django.utils.dateparse import parse_date

from inbox.services import tell_customer
from shop.services import check_upload

from .models import Appointment, PrescriptionPhoto, RecoveryUpdate, Vaccine
from .services import BookingError, local_now

_SALT = 'visit-file'
_DAYS = 30
MOST_PHOTOS = 10


def usual_vaccines(species):
    return [name for name, animals, _ in Vaccine.USUAL if not animals or species in animals]


# --- Private files ---------------------------------------------------------------

def file_url(item):
    """A link that cannot be guessed, for a prescription photo or the photo of a recovery update."""
    stored = item.file if isinstance(item, PrescriptionPhoto) else item.photo
    if not stored:
        return ''
    kind = 'p' if isinstance(item, PrescriptionPhoto) else 'u'
    return reverse('visit_file', args=[signing.dumps([kind, item.pk], salt=_SALT)])


def visit_file(request, token):
    try:
        kind, pk = signing.loads(token, salt=_SALT, max_age=_DAYS * 24 * 3600)
    except signing.BadSignature:
        raise Http404('This link is no longer valid. Open it again from your account.')
    item = (PrescriptionPhoto if kind == 'p' else RecoveryUpdate).objects.filter(pk=pk).first()
    stored = item and (item.file if kind == 'p' else item.photo)
    if not stored:
        raise Http404
    try:
        opened = stored.open('rb')
    except FileNotFoundError:
        raise Http404
    # Windows does not always know WebP, and a photo of an unknown type is downloaded instead of shown.
    known = 'image/webp' if stored.name.lower().endswith('.webp') else mimetypes.guess_type(stored.name)[0]
    return FileResponse(opened, content_type=known or 'application/octet-stream', headers={
        'Content-Disposition': 'inline', 'Cache-Control': 'private, no-store', 'Referrer-Policy': 'no-referrer',
        'X-Robots-Tag': 'noindex', 'X-Content-Type-Options': 'nosniff'})


def _forget_later(stored):
    """The file goes only after the database really dropped the record."""
    if stored:
        storage, name = stored.storage, stored.name
        transaction.on_commit(lambda: storage.delete(name))


def add_prescriptions(visit, files):
    files = [check_upload(f, allow_pdf=True) for f in files if f]
    if not files:
        return []
    if visit.prescriptions.count() + len(files) > MOST_PHOTOS:
        raise BookingError(f'One visit can have up to {MOST_PHOTOS} prescription photos.')
    added = [PrescriptionPhoto.objects.create(visit=visit, file=f) for f in files]
    tell_customer('BOOKING', f"The doctor's prescription for {visit.pet_name} is in your visits.",
                  f'{visit.pet_name}-এর প্রেসক্রিপশন আপনার ভিজিটের তালিকায় দেওয়া হয়েছে।', visit=visit)
    return added


def remove_prescriptions(visit, pks):
    for item in visit.prescriptions.filter(pk__in=[pk for pk in pks if str(pk).isdigit()]):
        _forget_later(item.file)
        item.delete()


# --- Recovery --------------------------------------------------------------------

_HOW = {'RECOVERED': ('has recovered', 'সুস্থ হয়েছে'), 'IMPROVING': ('is getting better', 'ভালো হচ্ছে')}


@transaction.atomic
def add_update(visit, data, photo=None):
    """A later note about the same visit. The newest one also becomes the result of the visit."""
    note, outcome = str(data.get('note') or '').strip()[:2000], str(data.get('outcome') or '')
    if outcome not in dict(Appointment.OUTCOME_CHOICES):
        outcome = ''
    try:
        day = parse_date(str(data.get('day') or '')) or local_now().date()
    except ValueError:
        raise BookingError('Please choose a valid date.')
    if day > local_now().date():
        raise BookingError('The day of an update cannot be in the future.')
    if day < visit.appointment_date:
        raise BookingError('The update must be after the visit.')
    photo = check_upload(photo)
    if not (note or outcome or photo):
        raise BookingError('Write how the pet is, or choose one of the buttons.')
    update = RecoveryUpdate.objects.create(visit=visit, day=day, outcome=outcome, note=note, photo=photo)
    _follow_newest(visit)
    how, how_bn = _HOW.get(outcome, ('has a new update', 'নতুন খবর আছে'))
    tell_customer('BOOKING', f'{visit.pet_name} {how}. The clinic wrote an update in your visits.',
                  f'{visit.pet_name}: {how_bn}। ক্লিনিক আপনার ভিজিটের তালিকায় খবর লিখেছে।', visit=visit)
    return update


def remove_update(visit, pk):
    item = visit.updates.filter(pk=pk).first() if str(pk).isdigit() else None
    if item:
        _forget_later(item.photo)
        item.delete()
        _follow_newest(visit)


def _follow_newest(visit):
    newest = visit.updates.exclude(outcome='').first()
    if newest and newest.outcome != visit.outcome:
        visit.outcome = newest.outcome
        visit.save(update_fields=['outcome', 'updated_at'])


# --- Vaccines on the patient page --------------------------------------------------

def _date(data, key):
    try:
        return parse_date(str(data.get(key) or '').strip())
    except ValueError:
        raise BookingError('Please choose a valid date.')


def _check(name, given_on, next_due):
    if given_on and given_on > local_now().date():
        raise BookingError('The day it was given cannot be in the future.')
    if given_on and next_due and next_due <= given_on:
        raise BookingError('The next date must be after the day it was given.')


def vaccine_rows(visit=None, data=None):
    """The list to tick: the usual ones with their animals, and anything else already on this visit."""
    have = {v.name: v for v in visit.vaccines.all()} if visit else {}
    sent = data.getlist('vac') if data else []
    rows = []
    for name, animals, days in [*Vaccine.USUAL, *((n, (), 365) for n in have if n not in Vaccine.COMMON)]:
        v = have.get(name)
        if data:
            on, given, due = name in sent, data.get(f'given:{name}', ''), data.get(f'next:{name}', '')
        else:
            on = v is not None
            given = v.given_on.isoformat() if v and v.given_on else ''
            due = v.next_due.isoformat() if v and v.next_due else ''
        rows.append({'name': name, 'animals': ' '.join(animals), 'days': days, 'on': on, 'given': given, 'next': due,
                     'full': name not in Vaccine.NOT_VACCINES and name in Vaccine.COMMON})
    return rows


@transaction.atomic
def save_vaccines(visit, data):
    """Makes the vaccines of this visit the same as what is ticked. Empty dates mean nobody knows them."""
    wanted = {}
    for name in data.getlist('vac'):
        name = name.strip()[:100]
        if name:
            wanted[name] = (_date(data, f'given:{name}'), _date(data, f'next:{name}'))
    other = str(data.get('other_vaccine') or '').strip()[:100]
    if other:
        wanted[other] = (_date(data, 'other_given'), _date(data, 'other_next'))
    have = {}
    for v in visit.vaccines.all():
        if v.name not in wanted or v.name in have:
            v.delete()
        else:
            have[v.name] = v
    for name, (given_on, next_due) in wanted.items():
        _check(name, given_on, next_due)
        v = have.get(name) or Vaccine(visit=visit, name=name, by_clinic=True)
        now = (given_on, next_due, visit.user_id, visit.pet_id, visit.pet_name)
        if v.pk is None or now != (v.given_on, v.next_due, v.user_id, v.pet_id, v.pet_name):
            v.given_on, v.next_due, v.user_id, v.pet_id, v.pet_name = now
            v.save()


def had_before(visit):
    """What the same pet got at other visits, or what its owner wrote down."""
    if visit.pet_id:
        return Vaccine.objects.filter(pet_id=visit.pet_id).exclude(visit=visit)[:12]
    if visit.owner_phone:
        return Vaccine.objects.filter(visit__owner_phone=visit.owner_phone, pet_name__iexact=visit.pet_name).exclude(visit=visit)[:12]
    return []
