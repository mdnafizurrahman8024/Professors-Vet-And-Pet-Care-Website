"""Rules for reviews, shared by the website and the app."""
from datetime import timedelta

from django.utils import timezone

from shop.pricing import PricingError
from shop.services import check_upload

from .models import Review

_TEXT = {'pet_name': 100, 'pet_species': 50, 'problem': 255, 'story': 3000}
_DAILY = 5


def add_review(user, data, photo=None):
    """New reviews wait until the clinic approves them. Raises PricingError with a message for the owner."""
    fields = {key: str(data.get(key) or '').strip()[:limit] for key, limit in _TEXT.items()}
    if not fields['pet_name'] or not fields['problem']:
        raise PricingError("Please enter your pet's name and what the problem was.")
    fields['pet_species'] = fields['pet_species'] or 'Other'
    for key in ('helped', 'treatment', 'service'):
        value = str(data.get(key) or '')
        if value not in ('1', '2', '3', '4', '5'):
            raise PricingError('Please give all three ratings.')
        fields[key] = int(value)
    if user.reviews.filter(created_at__gt=timezone.now() - timedelta(days=1)).count() >= _DAILY:
        raise PricingError('You have written several reviews today. Please come back tomorrow.')
    return Review.objects.create(user=user, photo=check_upload(photo), **fields)


def toggle_like(user, review):
    if review.likes.filter(pk=user.pk).exists():
        review.likes.remove(user)
        return False
    review.likes.add(user)
    return True
