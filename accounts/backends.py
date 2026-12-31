from django.contrib.auth.backends import ModelBackend
from django.db.models import Q
from .models import CustomUser

def phone_variants(text):
    """01712..., 8801712... and +8801712... are the same Bangladeshi number."""
    digits = ''.join(ch for ch in (text or '') if ch.isdigit())
    if digits.startswith('880') and len(digits) == 13:
        digits = digits[2:]
    if len(digits) == 11 and digits.startswith('01'):
        return [digits, f'88{digits}', f'+88{digits}']
    return [(text or '').strip()]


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
            user = CustomUser.objects.filter(
                Q(email__iexact=login_credential) | 
                Q(phone__in=phone_variants(login_credential)) |
                Q(username__iexact=login_credential)
            ).first()

            if user and user.check_password(password) and self.user_can_authenticate(user):
                return user
        except Exception:
            return None

        return None
