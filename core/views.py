from django.http import HttpResponse
from django.shortcuts import render
from shop.models import Product
from gallery.models import SurgeryCase
from appointments.services import active_services, is_open_now, next_free_slot
from community.models import Review
from news.models import NewsPost

def home(request):
    active = Product.objects.filter(is_active=True).select_related('category')
    # Any active products and cases when none are marked featured.
    featured_products = list(active.filter(is_featured=True)[:4]) or active[:4]
    cases = SurgeryCase.objects.filter(is_published=True).select_related('category')
    featured_cases = list(cases.filter(is_featured=True)[:3]) or cases[:3]

    return render(request, 'core/home.html', {
        'featured_products': featured_products,
        'featured_cases': featured_cases,
        'latest_news': NewsPost.objects.visible()[:3],
        'reviews': Review.objects.public().for_reader(None)[:12],
        'review_summary': Review.objects.public().summary(),
        'services': active_services(),
        'is_open_now': is_open_now(),
        'next_slot': next_free_slot(),
    })


def location(request):
    return render(request, 'core/location.html')


def privacy(request):
    """Also the page Google Play asks for: what is kept, and how an account is deleted."""
    return render(request, 'core/privacy.html')


def health(request):
    """The host asks this every few seconds, which also lets the daily reminders start without a visitor."""
    return HttpResponse('ok', content_type='text/plain')
