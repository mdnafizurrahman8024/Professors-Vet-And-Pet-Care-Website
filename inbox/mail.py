"""Emails go out after the change is saved, and never slow down or break the page."""
import logging
import threading

from django.conf import settings
from django.core.mail import EmailMessage
from django.db import transaction

log = logging.getLogger(__name__)


def can_email():
    return bool(settings.EMAIL_HOST)


def _deliver(message):
    try:
        message.send()
    except Exception as error:  # the message itself stays in the inbox either way
        log.warning('An email could not be sent: %s', type(error).__name__)


def send(to, subject, text, reply_to=None):
    to = [address for address in to if address and not address.endswith('.invalid')]  # demo people have such an address
    if not to or not can_email():
        return
    message = EmailMessage(' '.join(subject.split())[:150], text, None, to, reply_to=[reply_to] if reply_to else None)
    if settings.EMAIL_IN_BACKGROUND:
        transaction.on_commit(lambda: threading.Thread(target=_deliver, args=(message,), daemon=True).start())
    else:
        transaction.on_commit(lambda: _deliver(message))
