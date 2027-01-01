"""The admin's menu: the daily work in the first row, what is set up once in the row under it."""
from django import template

from core.templatetags.clinic import t

register = template.Library()

# key, icon, English, Bangla, address, pages shown as buttons inside it, other pages that belong to it
AREAS = [
    ('today', 'home', 'Today', 'আজ', '/admin/', [], ['dashboard']),
    ('patients', 'book', 'Patients', 'রোগী', '/admin/visits/', [], ['visits']),
    ('orders', 'cart', 'Orders', 'অর্ডার', '/admin/orders/', [
        ('orders', 'Orders', 'অর্ডার', '/admin/orders/'), ('payments', 'Payments', 'পেমেন্ট', '/admin/payments/'),
        ('sale', 'Sell here', 'ক্লিনিকে বিক্রি', '/admin/sale/')], []),
    ('messages', 'message', 'Messages', 'মেসেজ', '/admin/messages/', [], ['messages']),
    ('shop', 'shop', 'Shop', 'দোকান', '/admin/products/', [
        ('products', 'Products', 'পণ্য', '/admin/products/'), ('offers', 'Offers', 'অফার', '/admin/offers/')], ['categories']),
    ('gallery', 'gallery', 'Gallery', 'গ্যালারি', '/admin/cases/', [
        ('cases', 'Photos and videos', 'ছবি ও ভিডিও', '/admin/cases/'), ('reviews', 'Reviews', 'রিভিউ', '/admin/reviews/'),
        ('news', 'News', 'খবর', '/admin/news/')], ['case-categories']),
    ('accounts', 'money', 'Accounts', 'হিসাব', '/admin/accounts/', [
        ('accounts', 'All accounts', 'সব হিসাব', '/admin/accounts/'), ('cost', 'Cost', 'খরচ', '/admin/accounts/cost/'),
        ('income', 'Income', 'আয়', '/admin/accounts/income/')], []),
    ('results', 'chart', 'Results', 'ফলাফল', '/admin/results/', [], ['results']),
]

# key, icon, English, Bangla, address
SETUP = [
    ('booking', 'clock', 'Booking hours', 'বুকিংয়ের সময়', '/admin/booking/'),
    ('services', 'surgery', 'Services, fees', 'সেবা ও ফি', '/admin/services/'),
    ('clinic', 'user', 'Clinic, doctor', 'ক্লিনিক, ডাক্তার', '/admin/clinic/'),
    ('payment-methods', 'phone', 'Payment numbers', 'পেমেন্ট নম্বর', '/admin/payment-methods/'),
    ('customers', 'users', 'Customers', 'গ্রাহক', '/admin/customers/'),
    ('device', 'download', 'Install, alerts', 'অ্যাপ, নোটিশ', '/admin/device/'),
    ('demo', 'gallery', 'Demo data', 'ডেমো তথ্য', '/admin/demo/'),
]


@register.inclusion_tag('manage/_menu.html')
def panel_menu(active, unread):
    setup = setup_links(active)
    return {'unread': unread, 'setup': setup, 'in_setup': any(x['on'] for x in setup), 'areas': [
        {'icon': icon, 'label': t(english, bangla), 'url': url, 'badge': unread if key == 'messages' else 0,
         'on': active in others or any(active == page[0] for page in pages)}
        for key, icon, english, bangla, url, pages, others in AREAS]}


@register.simple_tag
def setup_links(active=''):
    return [{'icon': icon, 'label': t(english, bangla), 'url': url, 'on': key == active} for key, icon, english, bangla, url in SETUP]


@register.simple_tag(takes_context=True)
def page_above(context):
    """Where Back goes when the page was opened directly: /admin/visits/7/ belongs to /admin/visits/."""
    return context['request'].path.rstrip('/').rsplit('/', 1)[0] + '/'


@register.inclusion_tag('manage/_buttons.html')
def panel_pages(active):
    """The pages of the area that is open, as one row of buttons."""
    for *_, pages, _others in AREAS:
        if any(active == page[0] for page in pages):
            return {'buttons': [(url, t(english, bangla), key == active) for key, english, bangla, url in pages]}
    return {}


@register.inclusion_tag('manage/_buttons.html')
def choices(options, chosen, name):
    """Filters of a list. They wrap to a new line and never scroll sideways."""
    return {'buttons': [(f'?{name}={code}', label, code == chosen) for code, label in options]}


@register.filter
def money(value):
    """৳1,200, and -৳300 when more was spent than came in."""
    return f'{"-" if value < 0 else ""}৳{abs(value):,.0f}'
