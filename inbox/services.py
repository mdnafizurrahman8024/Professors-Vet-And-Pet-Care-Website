"""Messages between customers and the clinic, and the updates the system writes for both."""
from datetime import timedelta

from django.conf import settings
from django.db.models import Count, Max, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone

from accounts.admin_access import is_clinic_admin
from accounts.models import CustomUser
from core.bangla import to_bangla
from shop.pricing import PricingError

from .mail import send
from .models import Message
from .push import push
from .web_push import push_to_clinic

LONGEST = 2000
PER_HOUR = 40
CLINIC = "Professor's Vet & Pet Care"
SIGNATURE = f'{CLINIC}, Rajshahi'


def _clean(text, photo):
    text = str(text or '').strip()
    if not text and not photo:
        raise PricingError('Please write a message first.')
    if len(text) > LONGEST:
        raise PricingError(f'Please keep the message under {LONGEST} characters.')
    return text


# --- Written by people ---------------------------------------------------------

def write_to_clinic(user, text, photo=None):
    from shop.services import check_upload
    text = _clean(text, photo)
    recent = Message.objects.filter(sender=user, created_at__gt=timezone.now() - timedelta(hours=1)).count()
    if recent >= PER_HOUR:
        raise PricingError('You have sent many messages. Please wait a little, or call the clinic.')
    message = Message.objects.create(user=user, sender=user, to_clinic=True, text=text, photo=check_upload(photo))
    send(settings.ADMIN_EMAILS, f'New message from {user}',
         f'{user} wrote:\n\n{text or "(a photo)"}\n\nPhone: {user.phone or "not given"}\n\n'
         'Answer from Messages in the clinic admin.')
    push_to_clinic(str(user), text or 'Photo', text or 'ছবি', url=f'/admin/messages/{user.pk}/')
    return message


def write_to_customer(user, text, staff, photo=None):
    from shop.services import check_upload
    message = Message.objects.create(user=user, sender=staff, to_clinic=False, text=_clean(text, photo),
                                     photo=check_upload(photo))
    # Answering means the clinic has read what came before.
    read_by_clinic(user)
    send([user.email], 'The clinic answered your message', f'{message.text or "The clinic sent you a photo."}\n\nAnswer from Messages in the app or on the website.\n\n{SIGNATURE}')
    push({'user': user}, CLINIC, message.text or 'The clinic sent you a photo.', message.text or 'ক্লিনিক একটি ছবি পাঠিয়েছে।')
    return message


# --- Written by the system -------------------------------------------------------

def tell_customer(topic, text, text_bn, *, visit=None, order=None, user=None, email=True):
    """An update about a booking or an order. Without an account it can only go by email."""
    item = visit or order
    user = user or (item.user if item else None)
    if user:
        Message.objects.create(user=user, automatic=True, topic=topic, text=text, text_bn=text_bn, visit=visit, order=order)
        push({'user': user}, CLINIC, text, text_bn)
    if email:
        address = (visit.owner_email if visit else order.email if order else '') or (user.email if user else '')
        number = visit.booking_id if visit else order.order_number if order else ''
        name = dict(Message.TOPICS)[topic].split(' (')[0]
        send([address], f'{name} from the clinic' if topic == 'REMINDER' else f'{name} update, {number}', f'{text}\n\n{text_bn}\n\n{SIGNATURE}')


def tell_clinic(topic, text, *, visit=None, order=None, user=None):
    item = visit or order
    user = user or (item.user if item else None)
    Message.objects.create(user=user, to_clinic=True, automatic=True, topic=topic, text=text, visit=visit, order=order)
    send(settings.ADMIN_EMAILS, text.split('\n')[0], f'{text}\n\nOpen the clinic admin to answer.')
    push_to_clinic(CLINIC, text, to_bangla(text), url=f'/admin/visits/{visit.pk}/' if visit else f'/admin/orders/{order.pk}/' if order else '/admin/messages/')


def photo_of(user, pk):
    """The stored photo of one message, for the two sides of that conversation only."""
    lines = Message.objects.exclude(photo='').exclude(photo=None)
    if not is_clinic_admin(user):
        lines = lines.filter(user=user)
    return get_object_or_404(lines, pk=pk).photo


# --- Reading ---------------------------------------------------------------------

def mark_read(lines):
    lines.update(read_at=timezone.now())


def read_by_customer(user):
    mark_read(Message.objects.unread_by(user))


def read_by_clinic(user):
    """What this customer wrote. Alerts are ticked off on their own."""
    mark_read(Message.objects.unread_by_clinic().filter(user=user, automatic=False))


def conversations(query='', limit=100):
    """People who wrote to the clinic or were written to, latest first."""
    talks = CustomUser.objects.annotate(
        latest=Max('inbox__id', filter=Q(inbox__automatic=False)),
        waiting=Count('inbox', filter=Q(inbox__automatic=False, inbox__to_clinic=True, inbox__read_at=None)),
    ).exclude(latest=None)
    query = query.strip()
    if query:
        talks = talks.filter(Q(first_name__icontains=query) | Q(last_name__icontains=query)
                             | Q(phone__icontains=query) | Q(email__icontains=query))
    talks = list(talks.order_by('-latest')[:limit])
    last = Message.objects.in_bulk([person.latest for person in talks])
    return [{'user': person, 'last': last[person.latest], 'unread': person.waiting} for person in talks]
