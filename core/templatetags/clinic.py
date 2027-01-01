"""Small helpers for the public pages: two languages, icons and money."""
import re

from django import template
from django.conf import settings
from django.templatetags.static import static
from django.utils.html import conditional_escape, format_html
from django.utils.safestring import mark_safe

from core import bangla as bn

register = template.Library()
# A mobile number, in English or Bangla digits
PHONE = re.compile(r'(?:\+?(?:88|৮৮))?[0০][1১][3-9৩-৯](?:[ -]?\d){8}')
_PAIR = re.compile(r'^(.*?)\s*\(([^()]*[\u0980-\u09FF][^()]*)\)\s*$')

# Lucide icons (ISC licence), one stroke and one size everywhere.
_ICONS = {
    'home': '<path d="M15 21v-8a1 1 0 0 0-1-1h-4a1 1 0 0 0-1 1v8"/><path d="M3 10a2 2 0 0 1 .709-1.528l7-5.999a2 2 0 0 1 2.582 0l7 5.999A2 2 0 0 1 21 10v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
    'book': '<path d="M8 2v4M16 2v4M3 10h18"/><rect width="18" height="18" x="3" y="4" rx="2"/><path d="m9 16 2 2 4-4"/>',
    'shop': '<path d="M6 2 3 6v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V6l-3-4Z"/><path d="M3 6h18"/><path d="M16 10a4 4 0 0 1-8 0"/>',
    'gallery': '<rect width="18" height="18" x="3" y="3" rx="2"/><circle cx="9" cy="9" r="2"/><path d="m21 15-3.086-3.086a2 2 0 0 0-2.828 0L6 21"/>',
    'community': '<circle cx="11" cy="4" r="2"/><circle cx="18" cy="8" r="2"/><circle cx="20" cy="16" r="2"/><path d="M9 10a5 5 0 0 1 5 5v3.5a3.5 3.5 0 0 1-6.84 1.045Q6.52 17.48 4.46 16.84A3.5 3.5 0 0 1 5.5 10Z"/>',
    'user': '<circle cx="12" cy="8" r="5"/><path d="M20 21a8 8 0 0 0-16 0"/>',
    'cart': '<circle cx="8" cy="21" r="1"/><circle cx="19" cy="21" r="1"/><path d="M2.05 2.05h2l2.66 12.42a2 2 0 0 0 2 1.58h9.78a2 2 0 0 0 1.95-1.57l1.65-7.43H5.12"/>',
    'menu': '<path d="M4 6h16M4 12h16M4 18h16"/>',
    'close': '<path d="M18 6 6 18M6 6l12 12"/>',
    'sun': '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41"/>',
    'moon': '<path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z"/>',
    'system': '<rect width="20" height="14" x="2" y="3" rx="2"/><path d="M8 21h8M12 17v4"/>',
    'pin': '<path d="M20 10c0 4.993-5.539 10.193-7.399 11.799a1 1 0 0 1-1.202 0C9.539 20.193 4 14.993 4 10a8 8 0 0 1 16 0"/><circle cx="12" cy="10" r="3"/>',
    'phone': '<path d="M22 16.92v3a2 2 0 0 1-2.18 2 19.79 19.79 0 0 1-8.63-3.07 19.5 19.5 0 0 1-6-6 19.79 19.79 0 0 1-3.07-8.67A2 2 0 0 1 4.11 2h3a2 2 0 0 1 2 1.72 12.84 12.84 0 0 0 .7 2.81 2 2 0 0 1-.45 2.11L8.09 9.91a16 16 0 0 0 6 6l1.27-1.27a2 2 0 0 1 2.11-.45 12.84 12.84 0 0 0 2.81.7A2 2 0 0 1 22 16.92z"/>',
    'heart': '<path d="M19 14c1.49-1.46 3-3.21 3-5.5A5.5 5.5 0 0 0 16.5 3c-1.76 0-3 .5-4.5 2-1.5-1.5-2.74-2-4.5-2A5.5 5.5 0 0 0 2 8.5c0 2.3 1.5 4.05 3 5.5l7 7Z"/>',
    'offers': '<path d="M12.586 2.586A2 2 0 0 0 11.172 2H4a2 2 0 0 0-2 2v7.172a2 2 0 0 0 .586 1.414l8.704 8.704a2.426 2.426 0 0 0 3.42 0l6.58-6.58a2.426 2.426 0 0 0 0-3.42z"/><circle cx="7.5" cy="7.5" r=".5" fill="currentColor"/>',
    'bell': '<path d="M10.268 21a2 2 0 0 0 3.464 0"/><path d="M3.262 15.326A1 1 0 0 0 4 17h16a1 1 0 0 0 .74-1.673C19.41 13.956 18 12.499 18 8A6 6 0 0 0 6 8c0 4.499-1.411 5.956-2.738 7.326"/>',
    'message': '<path d="M7.9 20A9 9 0 1 0 4 16.1L2 22Z"/>',
    'send': '<path d="M14.536 21.686a.5.5 0 0 0 .937-.024l6.5-19a.496.496 0 0 0-.635-.635l-19 6.5a.5.5 0 0 0-.024.937l7.93 3.18a2 2 0 0 1 1.112 1.11z"/><path d="m21.854 2.147-10.94 10.939"/>',
    'money': '<rect width="20" height="12" x="2" y="6" rx="2"/><circle cx="12" cy="12" r="2"/><path d="M6 12h.01M18 12h.01"/>',
    'surgery': '<path d="M11 2v2M5 2v2M5 3H4a2 2 0 0 0-2 2v4a6 6 0 0 0 12 0V5a2 2 0 0 0-2-2h-1"/><path d="M8 15a6 6 0 0 0 12 0v-3"/><circle cx="20" cy="10" r="2"/>',
    'camera': '<path d="M14.5 4h-5L7 7H4a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V9a2 2 0 0 0-2-2h-3z"/><circle cx="12" cy="13" r="3"/>',
    'check': '<path d="M20 6 9 17l-5-5"/>',
    'lock': '<rect width="18" height="11" x="3" y="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/>',
    'mail': '<rect width="20" height="16" x="2" y="4" rx="2"/><path d="m22 7-8.97 5.7a1.94 1.94 0 0 1-2.06 0L2 7"/>',
    'facebook': '<path d="M18 2h-3a5 5 0 0 0-5 5v3H7v4h3v8h4v-8h3l1-4h-4V7a1 1 0 0 1 1-1h3z"/>',
    'globe': '<circle cx="12" cy="12" r="10"/><path d="M12 2a14.5 14.5 0 0 0 0 20 14.5 14.5 0 0 0 0-20M2 12h20"/>',
    'linkedin': '<path d="M16 8a6 6 0 0 1 6 6v7h-4v-7a2 2 0 0 0-4 0v7h-4v-7a6 6 0 0 1 6-6z"/><rect width="4" height="12" x="2" y="9"/><circle cx="4" cy="4" r="2"/>',
    'github': '<path d="M15 22v-4a4.8 4.8 0 0 0-1-3.5c3 0 6-2 6-5.5.08-1.25-.27-2.48-1-3.5.28-1.15.28-2.35 0-3.5 0 0-1 0-3 1.5-2.64-.5-5.36-.5-8 0C6 2 5 2 5 2c-.3 1.15-.3 2.35 0 3.5A5.4 5.4 0 0 0 4 9c0 3.5 3 5.5 6 5.5-.39.49-.68 1.05-.85 1.65S8.930 17.380 9 18v4"/><path d="M9 18c-4.510 2-5-2-7-2"/>',
    'expand': '<path d="M15 3h6v6M9 21H3v-6M21 3l-7 7M3 21l7-7"/>',
    'chart': '<path d="M3 3v16a2 2 0 0 0 2 2h16"/><path d="M18 17V9M13 17V5M8 17v-3"/>',
    'settings': '<path d="M21 4h-7M10 4H3M21 12h-9M8 12H3M21 20h-5M12 20H3M14 2v4M8 10v4M16 18v4"/>',
    'back': '<path d="m12 19-7-7 7-7M19 12H5"/>',
    'plus': '<path d="M5 12h14M12 5v14"/>',
    'download': '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M7 10l5 5 5-5M12 15V3"/>',
    'news': '<path d="M4 22h16a2 2 0 0 0 2-2V4a2 2 0 0 0-2-2H8a2 2 0 0 0-2 2v16a2 2 0 0 1-4 0v-9a2 2 0 0 1 2-2h2"/><path d="M18 14h-8M15 18h-5M10 6h8v4h-8z"/>',
    'users': '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.870M16 3.130a4 4 0 0 1 0 7.750"/>',
    'clock': '<circle cx="12" cy="12" r="10"/><path d="M12 6v6l4 2"/>',
    'logout': '<path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4M16 17l5-5-5-5M21 12H9"/>',
    'play': '<path d="m6 3 14 9-14 9V3z"/>',
}


def bangla():
    return bn.is_bangla()


@register.simple_tag
def t(english, bengali):
    return bengali if bangla() else english


@register.filter
def label(text):
    """'Dog (কুকুর)' becomes 'Dog' or 'কুকুর', whichever language the page is in."""
    match = _PAIR.match(str(text or ''))
    return match[2 if bangla() else 1] if match else text


@register.filter
def parts(text):
    """'Sat - Thu: 4 PM | Friday: 10 AM' on separate lines."""
    return [part.strip() for part in str(text or '').split('|') if part.strip()]


@register.filter
def quiet_phone(text):
    """People see a phone number in a notice; search engines are asked not to show it in their results."""
    return mark_safe(PHONE.sub(r'<span data-nosnippet>\g<0></span>', conditional_escape(text or '')))


@register.filter
def say(text):
    return bn.say(text or '')


@register.filter
def service(name):
    """The Bangla name of a service or a product that was saved under its English name."""
    return bn.name(name)


@register.simple_tag
def icon(name, css='w-5 h-5'):
    return format_html('<svg class="{}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" '
                       'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{}</svg>',
                       css, mark_safe(_ICONS[name]))


@register.simple_tag
def paws(steps):
    """A line of paw prints that walks across once when the page opens."""
    print_ = ('<svg viewBox="0 0 24 24" fill="currentColor" class="paw w-5 h-5 {}" style="animation-delay:{}ms;--turn:{}deg">'
              '<ellipse cx="5.500" cy="11" rx="2" ry="2.800"/><ellipse cx="9.500" cy="6" rx="2" ry="2.800"/>'
              '<ellipse cx="14.500" cy="6" rx="2" ry="2.800"/><ellipse cx="18.500" cy="11" rx="2" ry="2.800"/>'
              '<path d="M12 11c-3 0-5.600 3.400-5.600 6 0 2 1.500 2.700 2.900 2.700 1.100 0 1.700-.6 2.700-.6s1.600.6 2.700.6c1.400 0 2.900-.7 2.900-2.700 0-2.600-2.600-6-5.600-6Z"/></svg>')
    return mark_safe(''.join(print_.format('mt-5' if n % 2 else '', 250 + n * 160, 80 + (n % 2) * 20)
                             for n in range(int(steps))))


@register.filter
def taka(value):
    return f'৳{value:,.0f}' if value is not None else ''


@register.simple_tag
def rating(value):
    """Five stars. The empty ones are outlines, so 4 of 5 is readable without colour too."""
    stars = ''.join(f'<svg viewBox="0 0 24 24" class="w-[18px] h-[18px] {"fill-amber-500 stroke-amber-600 dark:fill-amber-400 dark:stroke-amber-400" if n <= value else "fill-none stroke-slate-400"}" '
                    'stroke-width="1.75" stroke-linejoin="round" aria-hidden="true"><path d="m12 2.8 2.9 5.9 6.500.9-4.700 4.600 1.100 6.400L12 17.600l-5.800 3 1.100-6.400-4.700-4.600 6.500-.9Z"/></svg>'
                    for n in range(1, 6))
    return format_html('<span class="inline-flex items-center gap-0.5" role="img" aria-label="{} / 5">{}</span>',
                       value, mark_safe(stars))


@register.simple_tag
def styles(name):
    """A new number after every change, so nobody sees a new page with the old styles."""
    return f"{static(f'css/{name}.css')}?v={int((settings.BASE_DIR / 'static' / 'css' / f'{name}.css').stat().st_mtime)}"
