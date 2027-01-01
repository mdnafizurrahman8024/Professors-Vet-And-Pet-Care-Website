import re

from django.contrib.auth.backends import ModelBackend
from django.core.cache import cache
from django.db.models import Q
from .models import CustomUser

def phone_variants(text):
    """01712..., 8801712... and +8801712... are the same Bangladeshi number."""
    digits = ''.join(str(int(ch)) for ch in (text or '') if ch.isdecimal())  # Bangla digits too
    if digits.startswith('880') and len(digits) == 13:
        digits = digits[2:]
    if len(digits) == 11 and digits.startswith('01'):
        return [digits, f'88{digits}', f'+88{digits}']
    return [(text or '').strip()]


def clean_number(text):
    """One way of writing each number, so nobody opens two accounts with it. None when it is not a phone number."""
    text = (text or '').strip()
    first, digits = phone_variants(text)[0], ''.join(str(int(ch)) for ch in text if ch.isdecimal())
    if re.fullmatch(r'01[3-9]\d{8}', first):
        return first
    abroad = text.startswith('+') and not digits.startswith('880') and 8 <= len(digits) <= 15
    return f'+{digits}' if abroad and re.fullmatch(r'\+[\d\s().-]+', text) else None


MAX_WRONG = 8
LOCK_SECONDS = 15 * 60


def _wrong_key(user):
    return f'wrong-passwords-{user.pk}'


class EmailOrPhoneBackend(ModelBackend):
    """
    Authenticate users with either Email, Phone number, or Username.
    """
    def authenticate(self, request, username=None, password=None, **kwargs):
        if username is None:
            username = kwargs.get('email') or kwargs.get('phone')
        
        if not username:
            return None

        # Clean phone or username string
        login_credential = username.strip()

        try:
            # Query by email, phone, or username
            # A username can look like somebody else's number, so it only counts when nothing else fits.
            user = CustomUser.objects.filter(
                Q(email__iexact=login_credential) | Q(phone__in=phone_variants(login_credential))
            ).first() or CustomUser.objects.filter(username__iexact=login_credential).first()

            if not user or cache.get(_wrong_key(user), 0) >= MAX_WRONG:
                return None  # after too many wrong tries even the right password waits
            if user.check_password(password) and self.user_can_authenticate(user):
                cache.delete(_wrong_key(user))
                return user
            cache.add(_wrong_key(user), 0, LOCK_SECONDS)
            cache.incr(_wrong_key(user))
        except Exception:
            return None

        return None
