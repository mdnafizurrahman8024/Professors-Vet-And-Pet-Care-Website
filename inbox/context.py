from django.conf import settings

from .mail import can_email
from .views import unread_count


def unread(request):
    if request.path.startswith(('/api/', '/admin/')):
        return {}
    user = getattr(request, 'user', None)
    return {'unread': unread_count(user) if user else 0, 'GOOGLE_CLIENT_ID': settings.GOOGLE_CLIENT_ID,
            'can_email': can_email()}
