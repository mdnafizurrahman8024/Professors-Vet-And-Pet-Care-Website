"""Consent for research, and deleting an account for good."""
from django.db import transaction

from appointments.models import Appointment, PrescriptionPhoto, RecoveryUpdate
from appointments.services import cancel
from community.models import Review
from inbox.models import Message
from inbox.services import tell_clinic
from results.research import scrub
from shop.models import Order
from shop.pricing import PricingError
from shop.services import set_order_status

from .admin_access import is_admin_email
from .models import Pet

_WORDS = ('symptoms', 'diagnosis', 'doctor_advice', 'prescribed_medicines', 'tests')


def is_yes(value):
    return str(value).lower() in ('1', 'true', 'on', 'yes')


def _files(user):
    """Every stored file that belongs to this person."""
    orders = Order.objects.filter(user=user)
    found = [user.avatar, *(p.photo for p in Pet.objects.filter(owner=user)), *(r.photo for r in Review.objects.filter(user=user)),
             *(m.photo for m in Message.objects.filter(user=user)),
             *(f for o in orders for f in (o.prescription_file, o.payment_proof)),
             *(p.file for p in PrescriptionPhoto.objects.filter(visit__user=user)),
             *(u.photo for u in RecoveryUpdate.objects.filter(visit__user=user))]
    return [(f.storage, f.name) for f in found if f]


def _remove(files):
    for storage, name in files:
        try:
            storage.delete(name)
        except Exception:  # the account is gone either way
            pass


@transaction.atomic
def delete_account(user, proof):
    """
    `proof` is the password, or for people who log in with Google or a code, their own email or phone.
    Treatment and sales records stay for the clinic's books, without anything that points to the person.
    """
    if is_admin_email(user.email) or user.is_superuser:
        raise PricingError('The clinic admin account cannot be deleted here.')
    proof = str(proof or '').strip()
    if user.has_usable_password():
        if not user.check_password(proof):
            raise PricingError('The current password is wrong.')
    elif not proof or proof.lower() not in ((user.email or '').lower(), user.phone or ''):
        raise PricingError('Type the email or phone number of this account to confirm.')
    orders = Order.objects.filter(user=user)
    if orders.filter(status__in=('PROCESSING', 'SHIPPED', 'CONFIRMED')).exists():
        raise PricingError('An order is still on its way to you. Please delete the account after it arrives, or call the clinic.')
    for order in orders.filter(status='PENDING'):
        set_order_status(order, 'CANCELLED')
    files, cancelled = _files(user), 0
    for visit in Appointment.objects.filter(user=user):
        if visit.can_change:
            cancel(visit)
            cancelled += 1
        for field in _WORDS:
            if getattr(visit, field):
                setattr(visit, field, scrub(getattr(visit, field), visit))
        visit.prescriptions.all().delete()  # the paper shows the owner's name
        for update in visit.updates.all():
            update.note, update.photo = scrub(update.note, visit), None
            update.save(update_fields=['note', 'photo'])
        visit.pet_name, visit.owner_name, visit.owner_phone, visit.owner_email, visit.owner_address = 'Pet', '', '', None, ''
        visit.cancel_reason = visit.offered_note = ''
        visit.user = visit.pet = None
        visit.save()
    orders.update(user=None, full_name='Deleted account', email='', phone='', shipping_address='', city='', order_notes='',
                  staff_note='', prescription_file='', payment_proof='')
    user.delete()  # pets, messages, reviews, vaccines, phones and log-ins go with it
    if cancelled:
        tell_clinic('BOOKING', f'A customer deleted their account. Bookings cancelled: {cancelled}')
    transaction.on_commit(lambda: _remove(files))
