from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import redirect, render

from accounts.admin_access import is_clinic_admin
from shop.pricing import PricingError

from .models import Message
from .services import read_by_customer, write_to_clinic


def unread_count(user):
    if not user.is_authenticated:
        return 0
    return (Message.objects.unread_by_clinic() if is_clinic_admin(user) else Message.objects.unread_by(user)).count()


@login_required
def inbox_page(request):
    if request.method == 'POST':
        try:
            write_to_clinic(request.user, request.POST.get('text'))
        except PricingError as error:
            messages.error(request, str(error))
        return redirect('inbox')
    topic = request.GET.get('topic', '')
    lines = Message.objects.for_customer(request.user).select_related('visit', 'order')
    if topic in dict(Message.TOPICS):
        lines = lines.filter(topic=topic)
    lines = list(lines[:200])
    # Only the newest message about an open offer gets the button.
    offer_line = next((m.pk for m in lines if m.automatic and m.topic == 'BOOKING' and m.visit and m.visit.offer), None)
    page = render(request, 'inbox/page.html', {'offer_line': offer_line, 'lines': lines[::-1], 'topic': topic, 'topics': Message.TOPICS})
    read_by_customer(request.user)
    return page


def count(request):
    return JsonResponse({'unread': unread_count(request.user)})
