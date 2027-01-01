from datetime import date

from django.http import Http404
from django.shortcuts import render

from core.models import ClinicInfo

from .numbers import results


def for_charts(data):
    """Adds bar sizes and month names, so the template only draws."""
    tallest = max([m['patients'] for m in data['months']] + [1])
    for row in data['months']:
        row['height'] = round(100 * row['patients'] / tallest)
        row['date'] = date.fromisoformat(f"{row['month']}-01")
    lists = [data[key] for key in ('products', 'species', 'breeds', 'diseases', 'services', 'surgeries')]
    for rows in [*lists, *[group['diseases'] for group in data['diseases_by_pet']]]:
        most = max([r['count'] for r in rows] + [1])
        for row in rows:
            row['width'] = max(2, round(100 * row['count'] / most))
    data['month_date'] = date.fromisoformat(f"{data['month']}-01") if data['month'] else None
    data['empty'] = not any(m['patients'] or m['items'] for m in data['months'])
    return data


def results_page(request):
    if not ClinicInfo.current().show_results:
        raise Http404
    return render(request, 'results/page.html', {'data': for_charts(results(request.GET.get('month', '')))})
