"""Bangla for everything the pages show: digits, times, dates, and the fixed words of the system."""
import re
from functools import lru_cache
from html import escape, unescape
from time import time

from django.apps import apps
from django.utils.translation import get_language

_DIGITS = str.maketrans('0123456789', '০১২৩৪৫৬৭৮৯')
_LATIN = re.compile(r'[A-Za-z]')
_PAIR = re.compile(r'^(.*?)\s*\(([^()]*[\u0980-\u09FF][^()]*)\)\s*$')
_CLOCK = re.compile(r'\b(\d{1,2}):(\d\d)\s?(AM|PM|am|pm|a\.m\.|p\.m\.|পূর্বাহ্ণ|অপরাহ্ণ|পূর্বাহ্ন|অপরাহ্ন)')
# Django shortens the months to 'জান.', which nobody writes.
_ENGLISH_DAYS = ['Mon', 'Tues', 'Wednes', 'Thurs', 'Fri', 'Satur', 'Sun']
_ENGLISH_MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December']
_SHORT = {'জান.': 'জানুয়ারি', 'ফেব.': 'ফেব্রুয়ারি', 'এপ্রি.': 'এপ্রিল', 'জুল.': 'জুলাই', 'আগ.': 'আগস্ট', 'সেপ্টে.': 'সেপ্টেম্বর',
          'অক্টো.': 'অক্টোবর', 'নভে.': 'নভেম্বর', 'ডিসে.': 'ডিসেম্বর'}
_MONTH = re.compile('|'.join(re.escape(short) for short in _SHORT))
DAYS = ['সোমবার', 'মঙ্গলবার', 'বুধবার', 'বৃহস্পতিবার', 'শুক্রবার', 'শনিবার', 'রবিবার']
MONTHS = ['জানুয়ারি', 'ফেব্রুয়ারি', 'মার্চ', 'এপ্রিল', 'মে', 'জুন', 'জুলাই', 'আগস্ট', 'সেপ্টেম্বর', 'অক্টোবর', 'নভেম্বর', 'ডিসেম্বর']


def is_bangla():
    return (get_language() or '').startswith('bn')


def digits(text):
    return str(text).translate(_DIGITS)


def clock(hour, minute):
    """16:00 is বিকাল ৪:০০."""
    part = next(name for until, name in ((4, 'রাত'), (6, 'ভোর'), (12, 'সকাল'), (15, 'দুপুর'), (18, 'বিকাল'), (20, 'সন্ধ্যা'), (24, 'রাত'))
                if hour < until)
    return digits(f'{part} {hour % 12 or 12}:{minute:02d}')


def _clock_text(match):
    hour = int(match[1]) % 12 + (12 if match[3][0] in 'Ppঅ' else 0)
    return clock(hour, int(match[2]))


def _token(match):
    word = match[0]
    count = sum(c.isdigit() for c in word)
    # References, transaction numbers, phone numbers and web addresses are read out and copied, so they stay.
    if not count or word.startswith('+') or _LATIN.search(word) or '&#' in word or (count >= 9 and not set(word.strip('.,;:()।')) & set('৳,')):
        return word
    return digits(word)


def numbers(text):
    """Times and digits of a ready text, leaving references and phone numbers alone."""
    text = _MONTH.sub(lambda m: _SHORT[m[0]], _CLOCK.sub(_clock_text, text))
    return re.sub(r'\S+', _token, text)


@lru_cache(maxsize=1)
def _pairs():
    """'Pending (অপেক্ষমাণ)' and every other choice that carries both languages."""
    found = {}
    for model in apps.get_models():
        for field in model._meta.fields:
            for _, text in field.flatchoices:
                match = _PAIR.match(str(text))
                if match:
                    found[str(text)] = match[2]
                    found.setdefault(match[1], match[2])
    return found


@lru_cache(maxsize=2)
def _names(minute):
    """Names and titles staff gave in both languages, so lists and old orders can show the Bangla one."""
    from appointments.models import Service
    from .bilingual import Bilingual
    found = dict(Service.objects.exclude(name_bn='').values_list('name', 'name_bn'))
    for model in Bilingual.__subclasses__():
        for field in {'name', 'title'} & set(model.BANGLA):
            for english, both in model.objects.exclude(bangla={}).values_list(field, 'bangla'):
                if both.get(field):
                    found.setdefault(english, both[field])
    return found


def name(text):
    """The Bangla name of a product or service that was saved under its English name, at most a minute old."""
    return (is_bangla() and text and _names(int(time() // 60)).get(text)) or text


@lru_cache(maxsize=1)
def _rules():
    from .words_bn import PATTERNS
    # Django writes the half of the day in Bangla on a Bangla page.
    return [(re.compile(f"^{pattern.replace('[AP]M', '(?:[AP]M|পূর্বাহ্ণ|অপরাহ্ণ|পূর্বাহ্ন|অপরাহ্ন)')}$", re.S), bangla)
            for pattern, bangla in PATTERNS]


@lru_cache(maxsize=4096)
def _look_up(text):
    """The Bangla text, or a pattern with its pieces, or None."""
    from .words_bn import WORDS
    if text in WORDS:
        return WORDS[text], ()
    if text in _pairs():
        return _pairs()[text], ()
    for rule, bangla in _rules():
        match = rule.match(text)
        if match:
            if '{day}' in bangla:
                bangla = bangla.replace('{day}', DAYS[_ENGLISH_DAYS.index(match[1])]).replace('{month}', MONTHS[_ENGLISH_MONTHS.index(match[3])])
            return bangla, match.groups()
    return None


def _known(text, names=None):
    names = _names(int(time() // 60)) if names is None else names
    if text in names:
        return names[text]
    found = _look_up(text)
    if not found:
        return None
    bangla, pieces = found
    return re.sub(r'\{(\d)\}', lambda m: _known(pieces[int(m[1]) - 1] or '', names) or pieces[int(m[1]) - 1] or '', bangla)


def to_bangla(text):
    """A message of the system in Bangla. A line that is not known stays as it is."""
    return '\n'.join(numbers(_known(' '.join(line.split())) or line) for line in str(text).split('\n'))


def say(text):
    """The same, but only on a Bangla page."""
    return to_bangla(text) if is_bangla() else str(text)


# --- Whole pages -----------------------------------------------------------------

_PARTS = re.compile(r'(<!--.*?-->|<(script|style|textarea)\b.*?</\2>|<(?:"[^"]*"|\'[^\']*\'|[^\'">])*>)', re.S | re.I)
_ATTRIBUTE = re.compile(r'(\s(?:placeholder|aria-label|title|alt|data-empty)=")([^"]+)(")')
_CONFIRM = re.compile(r"(confirm\(')([^']+)('\))")
_COPIED = re.compile(r'translate="no"')


def _text(raw):
    plain = unescape(raw)
    core = ' '.join(plain.split())
    if not _LATIN.search(core):
        return numbers(raw)
    found = ' | '.join(_known(part) or part for part in core.split(' | ')) if ' | ' in core else _known(core)
    if found is None:
        return numbers(raw)
    start, end = raw[:len(raw) - len(raw.lstrip())], raw[len(raw.rstrip()):]
    return start + escape(numbers(found), quote=False) + end


def _attribute(match):
    found = _known(' '.join(unescape(match[2]).split()))
    return match[1] + (escape(numbers(found)) if found else match[2]) + match[3]


def translate_page(html):
    """Puts the fixed words of a finished page in Bangla. What people typed is marked translate="no"."""
    out, last, keep = [], 0, False
    for part in _PARTS.finditer(html):
        raw, tag = html[last:part.start()], part[0]
        out.append(raw if keep or not raw.strip() else _text(raw))
        last = part.end()
        keep = bool(_COPIED.search(tag)) or (tag.startswith('<option') and 'value=' not in tag)
        if not part[2] and '="' in tag and not tag.startswith('<!'):
            tag = _CONFIRM.sub(_attribute, _ATTRIBUTE.sub(_attribute, tag))
        out.append(tag)
    out.append(html[last:])
    return ''.join(out)
