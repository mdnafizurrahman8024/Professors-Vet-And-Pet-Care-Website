"""Booking hours and services: everything on one page with one Save. Every page here is wrapped in staff_only by urls.py."""
from collections import Counter

from django.contrib import messages
from django.db import transaction
from django.shortcuts import redirect, render
from django.utils import timezone

from appointments.models import ClosedDate, DoctorSchedule, Service
from core.models import ClinicInfo
from core.templatetags.clinic import t

from . import forms


def _usual(days):
    """The minutes and patients most days have."""
    return {name: Counter(getattr(d, name) for d in days).most_common(1)[0][0] if days else 1
            for name in ('slot_duration_minutes', 'max_patients_per_slot')}


def booking_page(request):
    data = request.POST if request.method == 'POST' else None
    form = forms.BookingForm(data, instance=ClinicInfo.current())
    closed = forms.ClosedDateForm(data, prefix='closed', empty_permitted=True, use_required_attribute=False)
    schedule = sorted(DoctorSchedule.objects.all(), key=lambda d: (d.day_of_week + 2) % 7)  # the week starts on Saturday
    groups = []
    for kind, switch, title, note in (('VISIT', 'booking_open', 'Visits', 'People can book visits'),
                                      ('SURGERY', 'surgery_booking_open', 'Surgeries', 'A surgery also blocks the visits during it')):
        days = [d for d in schedule if d.kind == kind]
        groups.append({
            'kind': kind, 'title': title, 'note': note, 'switch': form[switch],
            'days': [forms.DayForm(data, instance=d, prefix=f'day{d.pk}') for d in days],
            'rules': forms.RulesForm(data, initial=_usual(days), prefix=kind)})
    if data is not None:
        parts = [form, closed, *(f for g in groups for f in (*g['days'], g['rules']))]
        if all([part.is_valid() for part in parts]):
            with transaction.atomic():
                form.save()
                if closed.has_changed():
                    closed.save()
                ClosedDate.objects.filter(pk__in=[pk for pk in data.getlist('open_again') if pk.isdigit()]).delete()
                for group in groups:
                    for day in group['days']:
                        if day.has_changed():
                            day.save()
                    # Only what was changed here, so a day with its own minutes keeps them.
                    changed = {name: group['rules'].cleaned_data[name] for name in group['rules'].changed_data}
                    if changed:
                        DoctorSchedule.objects.filter(kind=group['kind']).update(**changed)
            messages.success(request, 'Saved. The website and the app follow it now.')
            return redirect('manage_booking')
        messages.error(request, 'Not saved yet. Please look at the red notes.')
    return render(request, 'manage/booking.html', {
        'active': 'booking', 'form': form, 'groups': groups, 'closed': closed, 'INPUT': forms.INPUT,
        'closed_days': ClosedDate.objects.filter(date__gte=timezone.localdate())})


def services_page(request):
    data = request.POST if request.method == 'POST' else None
    fee = forms.FeeForm(data, instance=ClinicInfo.current())
    new = forms.NewServiceForm(data, prefix='new', empty_permitted=True, use_required_attribute=False)
    rows = [forms.ServiceRow(data if data is None or f's{x.pk}-row' in data else None, instance=x, prefix=f's{x.pk}')
            for x in Service.objects.all()]
    if data is not None:
        # A service added somewhere else while this page was open is not in the form, so it is left alone.
        sent = [row for row in rows if row.is_bound]
        if all([part.is_valid() for part in (fee, new, *sent)]):
            with transaction.atomic():
                fee.save()
                if new.has_changed():
                    new.save()
                for row in sent:
                    if row.has_changed():
                        row.save()
            messages.success(request, 'Saved. The website and the app now show the change.')
            return redirect('manage_services')
        messages.error(request, 'Not saved yet. Please look at the red notes.')
    return render(request, 'manage/services.html', {
        'active': 'services', 'fee': fee, 'new': new, 'INPUT': forms.INPUT, 'groups': [
            (title, empty, [row for row in rows if row.instance.kind == kind])
            for kind, title, empty in (('VISIT', 'Visits', t('Normal fee', 'সাধারণ ফি')), ('SURGERY', 'Surgeries', t('Told later', 'পরে জানাব')))]})
