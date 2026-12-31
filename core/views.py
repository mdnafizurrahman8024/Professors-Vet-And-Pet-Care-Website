from django.shortcuts import render
from shop.models import Product
from gallery.models import SurgeryCase
from appointments.services import active_services, is_open_now, next_free_slot
from community.models import Review
from news.models import NewsPost

def home(request):
    active = Product.objects.filter(is_active=True).select_related('category')
    featured_products = active.filter(is_featured=True)[:8]
    if not featured_products.exists():
        # Fallback to any active products if none marked featured
        featured_products = active[:8]

    featured_cases = SurgeryCase.objects.filter(is_published=True, is_featured=True)[:3]
    if not featured_cases.exists():
        featured_cases = SurgeryCase.objects.filter(is_published=True)[:3]

    return render(request, 'core/home.html', {
        'featured_products': featured_products[:4],
        'featured_cases': featured_cases,
        'latest_news': NewsPost.objects.visible()[:3],
        'reviews': Review.objects.public().for_reader(None)[:3],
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
