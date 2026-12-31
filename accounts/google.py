"""Sign in with Google. Off until GOOGLE_CLIENT_ID is set."""
from django.conf import settings
from django.db import transaction

from shop.pricing import PricingError

from .admin_access import is_admin_email
from .codes import email_proven
from .models import CustomUser


def _verify(token):
    from google.auth.transport.requests import Request
    from google.oauth2 import id_token
    return id_token.verify_oauth2_token(token, Request(), settings.GOOGLE_CLIENT_ID, clock_skew_in_seconds=10)


def google_user(token):
    """The account for a Google ID token, made on first use. Raises PricingError with a message."""
    if not settings.GOOGLE_CLIENT_ID:
        raise PricingError('Google sign-in is not set up yet.')
    try:
        claims = _verify(str(token or ''))
    except Exception:
        raise PricingError('Google could not confirm this sign-in. Please try again.')
    email = str(claims.get('email') or '').strip().lower()
    if not email or claims.get('email_verified') is not True:
        raise PricingError('This Google account has no confirmed email.')
    with transaction.atomic():
        user = CustomUser.objects.filter(email__iexact=email).first()
        if user:
            if not user.is_active:
                raise PricingError('This account is switched off. Please call the clinic.')
            email_proven(user)
            return user
        if is_admin_email(email):
            raise PricingError('The clinic account is not set up yet. Run "python manage.py set_admin" first.')
        return CustomUser.objects.create_user(
            email=email, first_name=str(claims.get('given_name') or claims.get('name') or '')[:150],
            last_name=str(claims.get('family_name') or '')[:150], is_verified=True)
