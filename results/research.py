"""Treatment records for research, without anything that points to an owner or a pet."""
import csv
import re

from django.utils.crypto import salted_hmac

from appointments.models import Appointment

COLUMNS = ['case', 'patient', 'consent', 'month', 'kind', 'service', 'species', 'breed_type', 'breed', 'sex', 'age', 'weight_kg',
           'temperature_c', 'vaccinated', 'vaccines', 'problem', 'diagnosis', 'tests', 'medicines', 'advice', 'outcome',
           'recovery', 'follow_up', 'prescription_photos', 'came_through']
_NUMBERS = re.compile(r'[+(]?[\d০-৯][\d০-৯\s().-]{6,}[\d০-৯]')
_EMAIL = re.compile(r'\S+@\S+')
_LINK = re.compile(r'(?:https?://|www\.)\S+', re.I)


def _code(prefix, value):
    return prefix + salted_hmac('research', str(value), algorithm='sha256').hexdigest()[:10]


def scrub(text, visit):
    """Free text often repeats a name or a phone number."""
    text = _EMAIL.sub('[email]', _LINK.sub('[link]', str(text or '')))
    text = _NUMBERS.sub('[number]', text)
    for name in {visit.pet_name, visit.owner_name, *(visit.owner_name or '').split()}:
        if len(name or '') > 2 and name.lower() not in ('pet', 'not', 'the', 'and'):
            text = re.sub(re.escape(name), '[name]', text, flags=re.I)
    return ' '.join(text.split())


def safe_cell(value):
    text = '' if value is None else str(value)
    # A spreadsheet would run a cell that starts like a formula.
    return f"'{text}" if text[:1] in ('=', '+', '-', '@', '\t', '\r') else text


def rows():
    visits = Appointment.objects.filter(status='COMPLETED').select_related('user').prefetch_related(
        'vaccines', 'updates', 'prescriptions').order_by('appointment_date', 'pk')
    for v in visits.iterator(chunk_size=500):
        same_patient = f'pet-{v.pet_id}' if v.pet_id else f'visit-{v.pk}'
        yield [safe_cell(x) for x in (
            _code('C', v.pk), _code('P', same_patient), 'yes' if v.research_ok or (v.user and v.user.research_ok) else 'no', f'{v.appointment_date:%Y-%m}', v.kind.lower(), v.service_type,
            v.pet_species, v.breed_type.lower(), scrub(v.pet_breed, v), v.pet_gender.lower(), scrub(v.pet_age, v), v.weight_kg, v.temperature_c,
            v.vaccinated.lower(), ', '.join(scrub(x.name, v) for x in v.vaccines.all()), scrub(v.symptoms, v), v.diagnosis, scrub(v.tests, v), scrub(v.prescribed_medicines, v),
            scrub(v.doctor_advice, v), v.outcome.lower(),
            # Days after the visit instead of dates, so nobody can be found by a date.
            '; '.join(f'day {(u.day - v.appointment_date).days}: ' + ' '.join(x for x in (u.outcome.lower(), scrub(u.note, v)) if x)
                      for u in reversed(v.updates.all())), f'{v.follow_up_date:%Y-%m}' if v.follow_up_date else '',
            len(v.prescriptions.all()), 'clinic' if v.source == 'CLINIC' else 'online')]


def write_csv(target):
    target.write('\ufeff')  # so Excel shows Bangla
    writer = csv.writer(target)
    writer.writerow(COLUMNS)
    writer.writerows(rows())
