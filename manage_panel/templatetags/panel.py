"""The admin's menu: eight areas, and the pages inside each one."""
from django import template

from core.templatetags.clinic import t

register = template.Library()

# key, icon, English, Bangla, address, pages shown as buttons inside it, other pages that belong to it
AREAS = [
    ('today', 'home', 'Today', 'আজ', '/admin/', [], ['dashboard']),
    ('patients', 'book', 'Patients', 'রোগী', '/admin/visits/', [], ['visits']),
    ('orders', 'shop', 'Orders', 'অর্ডার', '/admin/orders/', [
        ('orders', 'Orders', 'অর্ডার', '/admin/orders/'), ('payments', 'Payments', 'পেমেন্ট', '/admin/payments/'),
        ('sale', 'Sell here', 'ক্লিনিকে বিক্রি', '/admin/sale/')], []),
    ('messages', 'message', 'Messages', 'মেসেজ', '/admin/messages/', [], ['messages']),
    ('shop', 'offers', 'Shop', 'দোকান', '/admin/products/', [
        ('products', 'Products', 'পণ্য', '/admin/products/'), ('offers', 'Offers', 'অফার', '/admin/offers/')], ['categories']),
    ('gallery', 'gallery', 'Gallery', 'গ্যালারি', '/admin/cases/', [
        ('cases', 'Photos and videos', 'ছবি ও ভিডিও', '/admin/cases/'), ('reviews', 'Reviews', 'রিভিউ', '/admin/reviews/'),
        ('news', 'News', 'খবর', '/admin/news/')], ['case-categories']),
    ('results', 'chart', 'Results', 'ফলাফল', '/admin/results/', [], ['results']),
    ('settings', 'settings', 'Settings', 'সেটিংস', '/admin/settings/', [], [
        'settings', 'clinic', 'booking', 'services', 'payment-methods', 'schedule', 'closed-days', 'customers', 'device', 'demo']),
]

SETTINGS = [
    ('user', 'Clinic, doctor and fees', 'ক্লিনিক, ডাক্তার ও ফি', "Phone, address, doctor's photo", 'ফোন, ঠিকানা, ডাক্তারের ছবি', '/admin/clinic/'),
    ('clock', 'Booking days and hours', 'বুকিংয়ের দিন ও সময়', 'Open or close booking', 'বুকিং চালু বা বন্ধ', '/admin/booking/'),
    ('surgery', 'Services', 'সেবা', 'Visits and surgeries people can book', 'যে ভিজিট ও সার্জারি বুক করা যায়', '/admin/services/'),
    ('money', 'Payment numbers', 'পেমেন্ট নম্বর', 'bKash, Nagad, bank, cash', 'বিকাশ, নগদ, ব্যাংক, ক্যাশ', '/admin/payment-methods/'),
    ('users', 'Customers', 'গ্রাহক', 'People with an account', 'যাদের অ্যাকাউন্ট আছে', '/admin/customers/'),
    ('download', 'Install and notifications', 'অ্যাপ নামানো ও নোটিফিকেশন', 'On this phone or computer', 'এই ফোন বা কম্পিউটারে', '/admin/device/'),
    ('gallery', 'Demo data', 'ডেমো তথ্য', 'Sample pictures and patients, to show the site', 'সাইট দেখানোর জন্য নমুনা ছবি ও রোগী', '/admin/demo/'),
]


@register.inclusion_tag('manage/_menu.html')
def panel_menu(active, unread):
    return {'unread': unread, 'areas': [
        {'icon': icon, 'label': t(english, bangla), 'url': url, 'badge': unread if key == 'messages' else 0,
         'on': active in others or any(active == page[0] for page in pages)}
        for key, icon, english, bangla, url, pages, others in AREAS]}


@register.inclusion_tag('manage/_buttons.html')
def panel_pages(active):
    """The pages of the area that is open, as one row of equal buttons."""
    for *_, pages, _others in AREAS:
        if any(active == page[0] for page in pages):
            return {'buttons': [(url, t(english, bangla), key == active) for key, english, bangla, url in pages]}
    return {}


@register.inclusion_tag('manage/_buttons.html')
def choices(options, chosen, name):
    """Filters of a list, as a grid that never scrolls sideways."""
    return {'filters': True, 'buttons': [(f'?{name}={code}', label, code == chosen) for code, label in options]}


@register.simple_tag
def settings_tiles():
    return [{'icon': icon, 'title': t(en, bn), 'note': t(note, note_bn), 'url': url} for icon, en, bn, note, note_bn, url in SETTINGS]
