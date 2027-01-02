"""
The free plan at Render puts a site to sleep after 15 quiet minutes, and the next visitor then waits a minute at a black page.
So the site visits itself every ten minutes while people may come. It rests at night, because the plan has 750 hours
a month for all sites of the account together. AWAKE_HOURS=7-24 changes the hours, an empty AWAKE_HOURS turns it off.
"""
import logging
import os
import threading
import time
import urllib.request

from django.utils import timezone

EVERY = 10 * 60
log = logging.getLogger(__name__)


def hours():
    """(first hour, hour it ends) in Bangladesh, or None."""
    try:
        start, end = (int(part) for part in os.environ.get('AWAKE_HOURS', '7-24').split('-'))
    except ValueError:
        return None
    return (start, end) if 0 <= start < end <= 24 else None


def is_open(now=None):
    span = hours()
    return bool(span) and span[0] <= (now or timezone.localtime()).hour < span[1]


def visit(address):
    try:
        with urllib.request.urlopen(f'{address}/health/', timeout=30) as answer:
            return answer.status == 200
    except OSError as error:
        log.warning('The site could not visit itself: %s', error)
        return False


def _stay(address):
    while True:
        time.sleep(EVERY)
        if is_open():
            visit(address)


def start():
    """Only at Render, which gives every site its own public address in RENDER_EXTERNAL_URL."""
    address = os.environ.get('RENDER_EXTERNAL_URL', '').rstrip('/')
    if not address.startswith('https://') or not hours():
        return None
    thread = threading.Thread(target=_stay, args=(address,), daemon=True, name='awake')
    thread.start()
    return thread
