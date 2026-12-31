"""
Notifications of the admin app, straight to the browser (Web Push). They need no account anywhere:
the key pair comes from SECRET_KEY, so a new SECRET_KEY means turning notifications on again on each device.
"""
import base64
import hashlib
import json
import logging
import threading
from functools import lru_cache

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from django.conf import settings
from django.db import transaction

from .models import Browser

log = logging.getLogger(__name__)
_ORDER = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551  # of the P-256 curve


@lru_cache(maxsize=1)
def _private_key():
    number = int.from_bytes(hashlib.sha512(b'web-push:' + settings.SECRET_KEY.encode()).digest(), 'big')
    return ec.derive_private_key(number % (_ORDER - 1) + 1, ec.SECP256R1())


def public_key():
    raw = _private_key().public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    return base64.urlsafe_b64encode(raw).decode().rstrip('=')


def _contact():
    """Who sends them, for the push services: the address of this website, without a path."""
    return next((site for site in settings.CSRF_TRUSTED_ORIGINS if site.startswith('https://') and '*' not in site),
                'https://localhost')


def _deliver(notes):
    from py_vapid import Vapid02
    from pywebpush import WebPushException, webpush
    for pk, address, note in notes:
        try:
            webpush(address, json.dumps(note), vapid_private_key=Vapid02(_private_key()), vapid_claims={'sub': _contact()},
                    ttl=60 * 60 * 24, timeout=15)
        except WebPushException as error:
            status = getattr(error.response, 'status_code', None)
            if status in (403, 404, 410):  # turned off, or made with an older key
                Browser.objects.filter(pk=pk).delete()
            else:
                log.warning('A browser notification was refused: %s', status)
        except Exception as error:
            log.warning('A browser notification could not be sent: %s', type(error).__name__)


def push_to_clinic(title, text, text_bn='', url='/admin/messages/'):
    notes = [(b.pk, {'endpoint': b.endpoint, 'keys': {'p256dh': b.p256dh, 'auth': b.auth}},
              {'title': title[:120], 'body': ((text_bn if b.language == 'bn' else '') or text)[:240], 'url': url})
             for b in Browser.objects.filter(user__is_active=True, user__is_staff=True, user__email__in=settings.ADMIN_EMAILS)]
    if not notes:
        return
    if settings.EMAIL_IN_BACKGROUND:
        transaction.on_commit(lambda: threading.Thread(target=_deliver, args=(notes,), daemon=True).start())
    else:
        transaction.on_commit(lambda: _deliver(notes))
