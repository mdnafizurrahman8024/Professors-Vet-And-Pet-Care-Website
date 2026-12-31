from django.conf import settings

from accounts.admin_access import is_clinic_admin

from .mail import can_email
from .models import Message
from .views import unread_count


def unread(request):
    if request.path.startswith('/api/'):
        return {}
    user = getattr(request, 'user', None)
    if not user:
        count = 0
    elif request.path.startswith('/admin/'):
        count = Message.objects.unread_by_clinic().count() if is_clinic_admin(user) else 0
    else:
        count = unread_count(user)
    return {'unread': count, 'GOOGLE_CLIENT_ID': settings.GOOGLE_CLIENT_ID, 'can_email': can_email()}
