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


def _month_page(day):
    return redirect(f"{reverse('manage_accounts')}?{urlencode({'month': f'{day:%Y-%m}'})}")


def _form_parts(form):
    chosen = form['category'].value() or ''
    return {'form': form, 'chosen': chosen, 'INPUT': INPUT, 'today': timezone.localdate().isoformat(),
            'kinds': [('cost', Entry.COSTS), ('income', Entry.INCOMES)],
            'kind': 'income' if chosen in dict(Entry.INCOMES) else 'cost'}


def accounts_page(request):
    form = EntryForm(request.POST or None, request.FILES or None, staff=request.user)
    if request.method == 'POST' and form.is_valid():
        entry = form.save()
        messages.success(request, 'Saved in the accounts.')
        return _month_page(entry.day)
    first = book.month_start(request.GET.get('month', ''))
    now = book.month_start()
    parts = _form_parts(form)
    if request.GET.get('add') == 'income':
        parts['kind'] = 'income'
    return render(request, 'manage/accounts.html', {
        **parts, 'active': 'accounts', 'book': book.month_book(first), 'today_sums': book.today_sums() if first == now else None,
        'before': book.step(first, -1), 'after': book.step(first, 1) if first < now else None,
        'year': book.year(first), 'demo_there': demo.count() > 0, 'adding': 'add' in request.GET})


def entry_page(request, pk):
    entry = get_object_or_404(Entry, pk=pk)
    form = EntryForm(request.POST or None, request.FILES or None, instance=entry)
    if request.method == 'POST' and form.is_valid():
        entry = form.save()
        messages.success(request, 'Saved in the accounts.')
        return _month_page(entry.day)
    return render(request, 'manage/entry.html', {**_form_parts(form), 'active': 'accounts', 'entry': entry})


@require_POST
def entry_delete(request, pk):
    entry = get_object_or_404(Entry, pk=pk)
    day, receipt = entry.day, entry.receipt
    entry.delete()
    if receipt:
        receipt.storage.delete(receipt.name)
    messages.success(request, 'Deleted.')
    return _month_page(day)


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
