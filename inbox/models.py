from django.conf import settings
from django.db import models
from django.db.models import Q

from core.bangla import is_bangla, say, to_bangla
from core.storages import private_storage


class MessageQuerySet(models.QuerySet):
    def for_customer(self, user):
        """The conversation as the customer sees it: not the clinic's own alerts about them."""
        return self.filter(user=user).exclude(to_clinic=True, automatic=True)

    def unread_by(self, user):
        return self.filter(user=user, to_clinic=False, read_at=None)

    def unread_by_clinic(self):
        return self.filter(to_clinic=True, read_at=None)


class Message(models.Model):
    """
    One line between a customer and the clinic. A person wrote it, or the system did
    (automatic) because something happened to a booking, an order or a payment.
    """
    TOPICS = [('MESSAGE', 'Message (মেসেজ)'), ('BOOKING', 'Booking (বুকিং)'), ('ORDER', 'Order (অর্ডার)'),
              ('PAYMENT', 'Payment (পেমেন্ট)'), ('REMINDER', 'Reminder (মনে করিয়ে দেওয়া)')]

    # Empty for alerts about someone who booked or ordered without an account.
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, null=True, blank=True,
                             related_name='inbox')
    to_clinic = models.BooleanField(default=False)
    automatic = models.BooleanField(default=False)
    topic = models.CharField(max_length=10, choices=TOPICS, default='MESSAGE')
    text = models.TextField(blank=True)
    text_bn = models.TextField(blank=True, default='')
    photo = models.ImageField(upload_to='messages/', storage=private_storage, blank=True, null=True)
    visit = models.ForeignKey('appointments.Appointment', on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    order = models.ForeignKey('shop.Order', on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    sender = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True, blank=True)

    objects = MessageQuerySet.as_manager()

    class Meta:
        ordering = ['-created_at', '-id']
        indexes = [
            models.Index(fields=['user', '-created_at'], name='inbox_user_recent'),
            models.Index(fields=['to_clinic'], condition=Q(read_at=None), name='inbox_unread'),
        ]

    def __str__(self):
        return self.text[:60]

    @property
    def shown(self):
        """What the reader sees. What people typed is never translated."""
        if is_bangla() and self.automatic:
            return self.text_bn or to_bangla(self.text)
        return self.text

    @property
    def preview(self):
        return self.shown or say('Photo')


class Device(models.Model):
    """A phone that may be sent notifications. The token comes from Firebase and changes now and then."""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='devices')
    token = models.CharField(max_length=512, unique=True)
    language = models.CharField(max_length=2, default='en')
    updated_at = models.DateTimeField(auto_now=True)


class Browser(models.Model):
    """A phone or computer where the admin turned notifications on."""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='browsers')
    endpoint = models.TextField(unique=True)
    p256dh = models.CharField(max_length=200)
    auth = models.CharField(max_length=100)
    language = models.CharField(max_length=2, default='en')
    updated_at = models.DateTimeField(auto_now=True)
