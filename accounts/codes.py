"""One-time codes by email: log in without a password, choose a new password, confirm an email."""
import secrets
from datetime import timedelta

from django.core.cache import cache
from django.db import transaction
from django.db.models import F, Q
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac
from rest_framework.authtoken.models import Token

from inbox.mail import can_email, send
from shop.pricing import PricingError

from .backends import _wrong_key, phone_variants
from .models import CustomUser, EmailCode

MINUTES = 10
CLINIC_MINUTES = 30
TRIES = 5
PER_HOUR = 5
WRONG = 'This code is wrong or too old. Please ask for a new one.'
NO_EMAIL = 'Codes by email are not set up yet. Please call the clinic.'


def find_user(credential):
    credential = (credential or '').strip()
    if not credential:
        return None
    return CustomUser.objects.filter(
        Q(email__iexact=credential) | Q(phone__in=phone_variants(credential)), is_active=True).first()


def _digest(user, purpose, code):
    return salted_hmac('email-code', f'{user.pk}:{purpose}:{user.email}:{code}', algorithm='sha256').hexdigest()


def _new_code(user, purpose):
    code = f'{secrets.randbelow(10 ** 6):06d}'
    EmailCode.objects.filter(user=user, created_at__lte=timezone.now() - timedelta(days=1)).delete()
    EmailCode.objects.filter(user=user, purpose=purpose, used=False).update(used=True)
    EmailCode.objects.create(user=user, purpose=purpose, digest=_digest(user, purpose, code))
    return code


def clinic_code(user):
    """For an owner without an email who forgot the password. The clinic calls the number and reads it out."""
    return _new_code(user, 'CLINIC')


def send_code(user, purpose):
    """Says nothing about whether the account exists, so callers can give everyone the same answer."""
    if not can_email():
        raise PricingError(NO_EMAIL)
    if not user or not user.email:
        return
    now = timezone.now()
    sent = EmailCode.objects.filter(user=user, created_at__gt=now - timedelta(hours=1)).exclude(purpose='CLINIC')
    if sent.filter(created_at__gt=now - timedelta(seconds=45)).exists() or sent.count() >= PER_HOUR:
        return
    code = _new_code(user, purpose)
    send([user.email], f'{code} is your code',
         f"Your code for Professor's Vet & Pet Care is {code}\nআপনার কোড {code}\n\n"
         f'It works for {MINUTES} minutes. The clinic never asks for it, so do not share it.\n'
         'If you did not ask for a code, ignore this email.')


def check_code(user, purpose, code):
    """Uses the code up. Raises PricingError when it is wrong."""
    code = ''.join(ch for ch in str(code or '') if ch.isdigit())
    if user:
        with transaction.atomic():
            row = EmailCode.objects.select_for_update().filter(
                user=user, purpose=purpose, used=False, tries__lt=TRIES,
                created_at__gt=timezone.now() - timedelta(minutes=CLINIC_MINUTES if purpose == 'CLINIC' else MINUTES)).order_by('-id').first()
            if row and constant_time_compare(row.digest, _digest(user, purpose, code)):
                EmailCode.objects.filter(pk=row.pk).update(used=True)
                return user
            if row:
                EmailCode.objects.filter(pk=row.pk).update(tries=F('tries') + 1)
    raise PricingError(WRONG)


def new_password(user, password):
    """Saves it and signs out every device."""
    user.set_password(password)
    user.save(update_fields=['password', 'updated_at'])
    Token.objects.filter(user=user).delete()
    cache.delete(_wrong_key(user))
    return user


def reset_password(user, code, password):
    """With the code from the email, or the one the clinic gave on the phone. Only the first proves the email."""
    try:
        check_code(user, 'RESET', code)
        proven = True
    except PricingError:
        check_code(user, 'CLINIC', code)
        proven = False
    if proven:
        user.is_verified = True
        user.save(update_fields=['is_verified'])
    return new_password(user, password)


def email_proven(user):
    """
    The person showed they own this inbox. If nobody had shown that before, somebody else may have
    opened the account with this address, so the old password and logins stop working.
    Returns True when the old password was removed.
    """
    if user.is_verified:
        return False
    user.is_verified = True
    dropped = not user.is_staff and user.has_usable_password()
    if dropped:
        user.set_unusable_password()
        Token.objects.filter(user=user).delete()
    user.save(update_fields=['is_verified', 'password', 'updated_at'])
    return dropped
