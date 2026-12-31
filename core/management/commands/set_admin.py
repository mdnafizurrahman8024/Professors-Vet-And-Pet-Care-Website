import getpass
import os
import secrets

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from rest_framework.authtoken.models import Token


def make_admin(email, password):
    """Create the admin, or take over the account that already uses this email."""
    User = get_user_model()
    user = User.objects.filter(email__iexact=email).first()
    if user is None:
        user = User.objects.create_user(email=email, first_name='Clinic', last_name='Admin')
    user.is_staff = user.is_superuser = user.is_active = True
    user.set_password(password)
    user.save()
    Token.objects.filter(user=user).delete()  # signs out every phone that was logged in
    return user


class Command(BaseCommand):
    help = 'Set the password of the clinic admin. It is typed hidden and never shown.'

    def handle(self, *args, **options):
        email = settings.ADMIN_EMAILS[0]
        self.stdout.write(f'Admin email: {email}')
        password = getpass.getpass('New password (at least 10 characters, hidden): ')
        if password != getpass.getpass('Type it again: '):
            raise CommandError('The two passwords are different. Nothing was changed.')
        try:
            validate_password(password)
        except ValidationError as error:
            raise CommandError(' '.join(error.messages))
        if len(password) < 10:
            raise CommandError('Use at least 10 characters. Nothing was changed.')
        make_admin(email, password)
        self.stdout.write(self.style.SUCCESS('Done. Log in on the website or in the app with this email.'))


def ensure_admin(stdout, style):
    """Used on every deploy: adds the admin once and never resets a password staff changed."""
    email = settings.ADMIN_EMAILS[0]
    if get_user_model().objects.filter(email__iexact=email, is_staff=True).exists():
        stdout.write('Admin account already exists.')
        return
    password = os.environ.get('ADMIN_PASSWORD', '').strip()
    generated = not password
    password = password or secrets.token_urlsafe(12)
    make_admin(email, password)
    stdout.write(style.SUCCESS(f'Admin account ready: {email}'))
    if generated:
        stdout.write(style.WARNING(f'Generated admin password (shown only once): {password}'))
