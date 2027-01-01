"""The cash book: what came in, what was spent, and what is left. Every page here is wrapped in staff_only by urls.py."""
from urllib.parse import urlencode

from django.contrib import messages
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from core import demo
from ledger import book
from ledger.models import Entry

from .forms import INPUT, EntryForm


def _month_page(entry):
    """Back to the costs or the income of the month that was just changed."""
    page = reverse('manage_cost' if entry.is_cost else 'manage_income')
    return redirect(f"{page}?{urlencode({'month': f'{entry.day:%Y-%m}'})}")


def _months(request):
    first, now = book.month_start(request.GET.get('month', '')), book.month_start()
    return {'first': first, 'is_now': first == now, 'before': book.step(first, -1), 'after': book.step(first, 1) if first < now else None}


def _form_parts(form):
    chosen = form['category'].value() or ''
    return {'form': form, 'chosen': chosen, 'INPUT': INPUT, 'today': timezone.localdate().isoformat(),
            'kinds': [('cost', Entry.COSTS), ('income', Entry.INCOMES)],
            'kind': 'income' if chosen in dict(Entry.INCOMES) else 'cost'}


def accounts_page(request):
    """Everything together. Writing is done on the page for costs and the page for income."""
    months = _months(request)
    first = months['first']
    return render(request, 'manage/accounts.html', {
        **months, 'active': 'accounts', 'book': book.month_book(first), 'today_sums': book.today_sums() if months['is_now'] else None,
        'year': book.year(first), 'demo_there': demo.count() > 0})


def money_page(request, kind):
    """Only costs, or only income: write one down, and see those of the month."""
    form = EntryForm(request.POST or None, request.FILES or None, staff=request.user)
    if request.method == 'POST' and form.is_valid():
        entry = form.save()
        messages.success(request, 'Saved in the accounts.')
        return _month_page(entry)
    months = _months(request)
    return render(request, 'manage/money.html', {
        **_form_parts(form), **months, 'active': kind, 'kind': kind, 'adding': True, 'month': book.one_side(months['first'], kind == 'cost')})


def entry_page(request, pk):
    entry = get_object_or_404(Entry, pk=pk)
    form = EntryForm(request.POST or None, request.FILES or None, instance=entry)
    if request.method == 'POST' and form.is_valid():
        entry = form.save()
        messages.success(request, 'Saved in the accounts.')
        return _month_page(entry)
    return render(request, 'manage/entry.html', {
        **_form_parts(form), 'active': 'cost' if entry.is_cost else 'income', 'entry': entry, 'can_switch': True})


@require_POST
def entry_delete(request, pk):
    entry = get_object_or_404(Entry, pk=pk)
    receipt = entry.receipt
    entry.delete()
    if receipt:
        receipt.storage.delete(receipt.name)
    messages.success(request, 'Deleted.')
    return _month_page(entry)


def receipt(request, pk):
    entry = get_object_or_404(Entry, pk=pk)
    if not entry.receipt:
        raise Http404
    return FileResponse(entry.receipt.open('rb'), filename=entry.receipt.name.rsplit('/', 1)[-1])


def month_file(request):
    first = book.month_start(request.GET.get('month', ''))
    response = HttpResponse(content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = f'attachment; filename="accounts-{first:%Y-%m}.csv"'
    book.write_csv(response, first)
    return response
