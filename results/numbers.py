"""What the clinic did, counted by month. Used by the website, the app and both admin panels."""
from collections import Counter, defaultdict
from datetime import date

from django.utils import timezone

from accounts.models import Pet
from appointments.models import Appointment, Service
from shop.models import OrderItem, PaymentEvent

MONTHS = 12
PET_LABELS = dict(Pet.SPECIES_CHOICES)
BREED_LABELS = dict(Pet.BREED_TYPES)


def _back(day, months):
    index = day.year * 12 + day.month - 1 - months
    return date(index // 12, index % 12 + 1, 1)


def _top(counter, limit=10, labels=()):
    labels = dict(labels)
    return [{'name': name, 'label': labels.get(name, name), 'count': count} for name, count in counter.most_common(limit)]


def results(month='', private=False):
    """
    Totals for the last 12 months, and details for one of them ("2027-01") or all of them ("").
    Only completed visits count. Names and phone numbers are never included. Money needs private=True.
    """
    this_month = timezone.localdate().replace(day=1)
    keys = [_back(this_month, n).strftime('%Y-%m') for n in reversed(range(MONTHS))]
    if month not in keys:
        month = ''
    first = _back(this_month, MONTHS - 1)
    chosen = {month} if month else set(keys)

    totals = {key: {'month': key, 'patients': 0, 'surgeries': 0, 'items': 0} for key in keys}
    species, diseases, services, surgeries, places, breeds = (Counter() for _ in range(6))
    by_pet = defaultdict(Counter)
    visits = Appointment.objects.filter(status='COMPLETED', appointment_date__gte=first).order_by()
    for day, pet, disease, kind, service, source, breed in visits.values_list(
            'appointment_date', 'pet_species', 'diagnosis', 'kind', 'service_type', 'source', 'breed_type'):
        key = day.strftime('%Y-%m')
        if key not in totals:
            continue
        totals[key]['patients'] += 1
        totals[key]['surgeries'] += kind == 'SURGERY'
        if key in chosen:
            pet = pet or 'Other'
            species[pet] += 1
            if breed:
                breeds[breed] += 1
            places['clinic' if source == 'CLINIC' else 'online'] += 1
            (surgeries if kind == 'SURGERY' else services)[service] += 1
            if disease:
                diseases[disease] += 1
                by_pet[pet][disease] += 1

    names = {s.name: s.label for s in Service.objects.all()}
    products = Counter()
    sold = OrderItem.objects.filter(order__created_at__date__gte=first).exclude(order__status='CANCELLED').order_by()
    for created, name, quantity in sold.values_list('order__created_at', 'product_name', 'quantity'):
        key = timezone.localtime(created).strftime('%Y-%m')
        if key in totals:
            totals[key]['items'] += quantity
            if key in chosen:
                products[name] += quantity

    data = {
        'month': month, 'months': list(totals.values()),
        'patients': sum(t['patients'] for k, t in totals.items() if k in chosen),
        'surgery_count': sum(t['surgeries'] for k, t in totals.items() if k in chosen),
        'items_sold': sum(t['items'] for k, t in totals.items() if k in chosen),
        'products': _top(products), 'species': _top(species, labels=PET_LABELS), 'diseases': _top(diseases),
        'breeds': _top(breeds, labels=BREED_LABELS),
        'services': _top(services, labels=names), 'surgeries': _top(surgeries, labels=names),
        'diseases_by_pet': [{'name': name, 'label': PET_LABELS.get(name, name), 'diseases': _top(by_pet[name], 5)}
                            for name, _ in species.most_common() if by_pet[name]],
    }
    if private:
        money = Counter()
        paid = PaymentEvent.objects.filter(status='PAID', created_at__date__gte=first).select_related('order', 'visit')
        latest = {(e.order_id, e.visit_id): e for e in paid.order_by('created_at')}  # one payment counts once
        for event in latest.values():
            if (event.order or event.visit).payment_status == 'PAID':
                money[timezone.localtime(event.created_at).strftime('%Y-%m')] += event.amount
        for key, row in totals.items():
            row['money'] = money[key]
        data |= {
            'money': sum(amount for key, amount in money.items() if key in chosen),
            'online': places['online'], 'at_clinic': places['clinic'],
            'without_disease': data['patients'] - sum(diseases.values()),
        }
    return data
