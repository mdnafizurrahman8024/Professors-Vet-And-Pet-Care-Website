"""The clinic's cash book: paid visits and sales come in by themselves, costs are written down. Only for the admin."""
import csv
from collections import Counter
from datetime import date, timedelta

from django.db.models import Sum
from django.urls import reverse
from django.utils import timezone

from results.research import safe_cell
from shop.payments import received

from .models import Entry

LABELS = dict(Entry.COSTS + Entry.INCOMES)
# Money that came in by itself, under the same names as the hand-written kinds.
VISIT, SALE = 'TREATMENT', 'SALE'


def month_start(text=''):
    """'2027-01' as a date. Anything unreadable or in the future is this month."""
    now = timezone.localdate().replace(day=1)
    try:
        chosen = date.fromisoformat(f'{text}-01')
    except ValueError:
        return now
    return min(chosen, now)


def step(first, months):
    index = first.year * 12 + first.month - 1 + months
    return date(index // 12, index % 12 + 1, 1)


def _automatic(first, end):
    for day, item, amount in received(first, end):
        order = hasattr(item, 'order_number')
        yield {
            'day': day, 'cost': False, 'auto': True, 'amount': amount, 'category': SALE if order else VISIT,
            'what': item.order_number if order else item.booking_id,
            'who': item.pet_name if not order else '' if item.source == 'CLINIC' else item.full_name,
            'url': reverse('manage_order' if order else 'manage_visit', args=[item.pk])}


def _written(first, end):
    for e in Entry.objects.filter(day__gte=first, day__lt=end):
        yield {'day': e.day, 'cost': e.is_cost, 'auto': False, 'amount': e.amount, 'category': e.category, 'what': e.note, 'who': '',
               'url': reverse('manage_entry', args=[e.pk]), 'receipt': reverse('manage_receipt', args=[e.pk]) if e.receipt else ''}


def _sums(rows):
    income = sum(r['amount'] for r in rows if not r['cost'])
    cost = sum(r['amount'] for r in rows if r['cost'])
    return {'income': income, 'cost': cost, 'left': income - cost}


def month_rows(first):
    """Every line of one month, the newest day first."""
    end = step(first, 1)
    rows = [{**r, 'label': LABELS[r['category']]} for r in (*_written(first, end), *_automatic(first, end))]
    return sorted(rows, key=lambda r: r['day'], reverse=True)


def _by_kind(rows, cost):
    sums = Counter()
    for r in rows:
        if r['cost'] == cost:
            sums[r['label']] += r['amount']
    most = max(sums.values(), default=1)
    return [{'label': label, 'amount': amount, 'width': max(2, round(100 * amount / most))} for label, amount in sums.most_common()]


def month_book(first):
    rows = month_rows(first)
    days = {}
    for row in rows:
        days.setdefault(row['day'], []).append(row)
    return {
        'first': first, 'rows': rows, **_sums(rows),
        'days': [{'day': day, 'rows': lines, **_sums(lines)} for day, lines in days.items()],
        'costs': _by_kind(rows, True), 'incomes': _by_kind(rows, False)}


def one_side(first, cost):
    """Only the costs of a month, or only its income."""
    rows, today = month_rows(first), timezone.localdate()
    lines = [r for r in rows if r['cost'] == cost]
    return {'rows': lines, 'total': sum(r['amount'] for r in lines), 'kinds': _by_kind(rows, cost),
            'today': sum(r['amount'] for r in lines if r['day'] == today)}


def _between(first, end):
    return _sums([*_written(first, end), *_automatic(first, end)])


def today_sums():
    today = timezone.localdate()
    return _between(today, today + timedelta(days=1))


def month_sums():
    first = month_start()
    return _between(first, step(first, 1))


def year(last, months=12):
    """Income and cost of each month up to `last`, with bar heights on one scale."""
    first, end = step(last, 1 - months), step(last, 1)
    found = {step(first, n): {'month': step(first, n), 'income': 0, 'cost': 0} for n in range(months)}
    for day, _, amount in received(first, end):
        found[day.replace(day=1)]['income'] += amount
    written = Entry.objects.filter(day__gte=first, day__lt=end).order_by().values_list('day', 'category').annotate(Sum('amount'))
    costs = dict(Entry.COSTS)
    for day, category, amount in written:
        found[day.replace(day=1)]['cost' if category in costs else 'income'] += amount
    tallest = max([1, *(m[k] for m in found.values() for k in ('income', 'cost'))])
    return [{**m, 'left': m['income'] - m['cost'], 'income_height': round(100 * m['income'] / tallest),
             'cost_height': round(100 * m['cost'] / tallest)} for m in found.values()]


def write_csv(target, first):
    """The month for Excel. Names of customers stay out, only the booking or order number is there."""
    target.write('\ufeff')  # so Excel shows Bangla
    writer = csv.writer(target)
    writer.writerow(['Date', 'Kind', 'Details', 'Income', 'Cost'])
    rows = month_rows(first)[::-1]
    for r in rows:
        writer.writerow([r['day'].isoformat(), r['label'], safe_cell(r['what']), '' if r['cost'] else r['amount'], r['amount'] if r['cost'] else ''])
    total = _sums(rows)
    writer.writerow(['Total', '', '', total['income'], total['cost']])
    writer.writerow(['Left', '', '', total['left'], ''])
