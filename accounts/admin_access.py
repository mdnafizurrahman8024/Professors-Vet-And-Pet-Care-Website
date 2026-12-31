"""Only the clinic's own email can open the admin, whatever flags an account has."""
from django.conf import settings
from django.contrib.auth.models import AnonymousUser
from rest_framework.permissions import BasePermission


def is_admin_email(email):
    return (email or '').strip().lower() in settings.ADMIN_EMAILS


def is_clinic_admin(user):
    return bool(user and user.is_authenticated and user.is_active and user.is_staff and is_admin_email(user.email))


class IsClinicAdmin(BasePermission):
    def has_permission(self, request, view):
        return is_clinic_admin(request.user)


def template_context(request):
    return {'is_clinic_admin': is_clinic_admin(getattr(request, 'user', AnonymousUser()))}
