"""What Google and other search engines are told: which pages exist, what each is about, and which ones are private."""
import json

from django.conf import settings
from django.http import HttpResponse
from django.shortcuts import render
from django.urls import reverse
from django.utils.html import strip_tags
from django.utils.safestring import mark_safe
from django.utils.text import Truncator

from appointments.models import DoctorSchedule
from gallery.models import SurgeryCase
from news.models import NewsPost
from shop.models import Product

from .models import ClinicInfo, DemoItem
from .templatetags.clinic import PHONE, t

# The public pages, and the text under their name in the search results.
PAGES = {
    'home': ('Vet clinic in Rajshahi for dogs, cats, birds and rabbits. Check-ups, vaccines, surgery, medicine and pet food. Book a visit online.',
             'রাজশাহীতে কুকুর, বিড়াল, পাখি ও খরগোশের চিকিৎসা। চেকআপ, টিকা, সার্জারি, ওষুধ ও পেট ফুড। অনলাইনে ভিজিট বুক করুন।'),
    'book_appointment': ('Book a visit or a surgery with a veterinary doctor in Rajshahi. Choose a day and a free time.',
                         'রাজশাহীতে পশু চিকিৎসকের ভিজিট বা সার্জারি বুক করুন। দিন ও খালি সময় বেছে নিন।'),
    'shop_home': ('Pet food, medicine, toys and accessories for dogs, cats and birds in Rajshahi.',
                  'রাজশাহীতে কুকুর, বিড়াল ও পাখির খাবার, ওষুধ, খেলনা ও সরঞ্জাম।'),
    'gallery_list': ('Photos and videos of surgeries and treatments at the clinic in Rajshahi.',
                     'রাজশাহীর ক্লিনিকে করা সার্জারি ও চিকিৎসার ছবি ও ভিডিও।'),
    'news_list': ('Offers and news from the vet clinic and pet shop in Rajshahi.', 'রাজশাহীর পশু ক্লিনিক ও পেট শপের অফার ও খবর।'),
    'community': ('Reviews and stories from pet owners in Rajshahi.', 'রাজশাহীর পোষা প্রাণীর মালিকদের রিভিউ ও অভিজ্ঞতা।'),
    'location': ('Map, address and opening hours of the vet clinic in Rajshahi.',
                 'রাজশাহীর পশু ক্লিনিকের ম্যাপ, ঠিকানা ও খোলার সময়।'),
    'privacy': ('What is kept about you, and how to delete it.', 'আপনার কোন তথ্য রাখা হয়, আর কীভাবে মুছবেন।'),
}
# One product, case or post: its name in the page's context, and the field that describes it.
DETAILS = {'product_detail': ('product', 'short_description', ('image',)),
           'gallery_detail': ('case', 'case_summary', ('primary_image', 'after_image', 'before_image')),
           'news_detail': ('post', 'summary', ('image',))}
PRIVATE = ('/admin/', '/api/', '/accounts/', '/messages/', '/slip/', '/prescription/', '/visit-file/', '/appointments/api/',
           '/appointments/confirmation/', '/shop/cart/', '/shop/checkout/', '/shop/order/', '/shop/api/')
_DAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']


def _demo(label):
    return DemoItem.objects.filter(model=label).values_list('item', flat=True)


def page_tags(context):
    """Everything base.html writes in the head for the page that is open."""
    request = context.get('request')
    match = getattr(request, 'resolver_match', None)
    name = match.url_name if match else None
    image, item = '', None
    if name in PAGES:
        about = t(*PAGES[name])
    elif name in DETAILS and context.get(DETAILS[name][0]):
        key, field, pictures = DETAILS[name]
        item = context[key]
        about = Truncator(' '.join(PHONE.sub('', strip_tags(getattr(item.tr, field) or '')).split())).chars(155)
        image = next((getattr(item, p).url for p in pictures if getattr(item, p)), '')
        if DemoItem.objects.filter(model=item._meta.label_lower, item=item.pk).exists():
            return {'hidden': True}  # a sample is never a search result
    else:
        return {'hidden': True}
    address = request.build_absolute_uri(request.path)
    return {
        'about': about, 'english': address, 'bangla': f'{address}?lang=bn', 'address': t(address, f'{address}?lang=bn'),
        'image': request.build_absolute_uri(image or '/static/images/logo.png'), 'kind': 'article' if name == 'news_detail' else 'website',
        'proof': settings.GOOGLE_SITE_VERIFICATION, 'clinic_data': _clinic_data(request) if name in ('home', 'location') else ''}


def _clinic_data(request):
    """The clinic as a business, so Google can show its address and hours. The clinic does not want its phone number there."""
    clinic, home = ClinicInfo.current(), request.build_absolute_uri('/')
    data = {
        '@context': 'https://schema.org', '@type': 'VeterinaryCare', '@id': f'{home}#clinic', 'name': clinic.clinic_name,
        'alternateName': ['PVPC Rajshahi', 'pvpcrajshahi'],
        'url': home, 'image': request.build_absolute_uri('/static/images/logo.png'),
        'address': {'@type': 'PostalAddress', 'streetAddress': clinic.clinic_physical_address, 'addressLocality': 'Rajshahi', 'addressCountry': 'BD'},
        'geo': {'@type': 'GeoCoordinates', 'latitude': float(clinic.map_latitude), 'longitude': float(clinic.map_longitude)},
        'openingHoursSpecification': [
            {'@type': 'OpeningHoursSpecification', 'dayOfWeek': _DAYS[d.day_of_week], 'opens': f'{d.start_time:%H:%M}', 'closes': f'{d.end_time:%H:%M}'}
            for d in DoctorSchedule.objects.filter(kind='VISIT', is_available=True)],
        'employee': {'@type': 'Person', 'name': clinic.doctor_name, 'jobTitle': 'Veterinarian'}}
    if clinic.facebook_url:
        data['sameAs'] = [clinic.facebook_url]
    return mark_safe(json.dumps(data, ensure_ascii=False).replace('<', '\\u003c'))


def robots(request):
    lines = ['User-agent: *', *(f'Disallow: {path}' for path in PRIVATE), '', f"Sitemap: {request.build_absolute_uri('/sitemap.xml')}", '']
    return HttpResponse('\n'.join(lines), content_type='text/plain')


def sitemap(request):
    """Every public page, in both languages. Demo records are left out."""
    found = [(reverse(name), None) for name in PAGES]
    found += [(reverse('product_detail', args=[p.slug]), p.updated_at)
              for p in Product.objects.filter(is_active=True).exclude(pk__in=_demo('shop.product')).only('slug', 'updated_at')]
    found += [(reverse('gallery_detail', args=[pk]), None) for pk in SurgeryCase.objects.filter(
        is_published=True).exclude(pk__in=_demo('gallery.surgerycase')).values_list('pk', flat=True)]
    found += [(reverse('news_detail', args=[pk]), None) for pk in NewsPost.objects.visible().exclude(
        pk__in=_demo('news.newspost')).values_list('pk', flat=True)]
    return render(request, 'core/sitemap.xml', {
        'pages': [(request.build_absolute_uri(path), changed) for path, changed in found]}, content_type='application/xml')
