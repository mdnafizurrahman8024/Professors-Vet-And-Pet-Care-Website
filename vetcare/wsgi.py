"""
WSGI config for vetcare project.

It exposes the WSGI callable as a module-level variable named ``application``.

For more information on this file, see
https://docs.djangoproject.com/en/6.1/howto/deployment/wsgi/
"""

import os

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.core.wsgi import get_wsgi_application

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'vetcare.settings')

application = get_wsgi_application()

# The example key is public. With it, anyone could forge payment slips and password links.
if not settings.DEBUG and settings.SECRET_KEY.startswith('django-insecure-'):
    raise ImproperlyConfigured('Set SECRET_KEY to a long random text before opening the site to others.')

from core import awake  # noqa: E402  (needs the settings above)

awake.start()
