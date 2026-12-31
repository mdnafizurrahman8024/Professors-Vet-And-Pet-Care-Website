"""
Notifications of the customers' app through Firebase (free). The clinic's own go through web_push. Nothing is sent until FIREBASE_SERVICE_ACCOUNT is set.
The text also stays in Messages, so a lost notification loses nothing.
"""
import json
import logging
import threading

import requests
from django.conf import settings
from django.db import transaction

from .models import Device

log = logging.getLogger(__name__)
_SCOPE = 'https://www.googleapis.com/auth/firebase.messaging'
_account = None


def can_push():
    return bool(settings.FIREBASE_SERVICE_ACCOUNT)


def _access():
    """The project id and a fresh access token."""
    global _account
    from google.auth.transport.requests import Request
    from google.oauth2.service_account import Credentials
    if _account is None:
        _account = Credentials.from_service_account_info(json.loads(settings.FIREBASE_SERVICE_ACCOUNT), scopes=[_SCOPE])
    if not _account.valid:
        _account.refresh(Request())
    return _account.project_id, _account.token


def _deliver(notes):
    try:
        project, token = _access()
        for device_token, title, body, data in notes:
            answer = requests.post(
                f'https://fcm.googleapis.com/v1/projects/{project}/messages:send', timeout=15,
                headers={'Authorization': f'Bearer {token}'},
                json={'message': {'token': device_token, 'notification': {'title': title, 'body': body}, 'data': data,
                                  'android': {'priority': 'high', 'notification': {'channel_id': 'updates'}}}})
            if answer.status_code == 404:  # the app was removed from that phone
                Device.objects.filter(token=device_token).delete()
            elif not answer.ok:
                log.warning('A notification was refused: %s', answer.status_code)
    except Exception as error:
        log.warning('Notifications could not be sent: %s', type(error).__name__)


def push(users, title, text, text_bn=''):
    """`users` is a filter for the owners of the phones, such as {'user': person}."""
    if not can_push():
        return
    notes = [(d.token, title, ((text_bn if d.language == 'bn' else '') or text)[:240], {'page': 'messages'})
             for d in Device.objects.filter(user__is_active=True, **users)]
    if not notes:
        return
    if settings.EMAIL_IN_BACKGROUND:
        transaction.on_commit(lambda: threading.Thread(target=_deliver, args=(notes,), daemon=True).start())
    else:
        transaction.on_commit(lambda: _deliver(notes))
