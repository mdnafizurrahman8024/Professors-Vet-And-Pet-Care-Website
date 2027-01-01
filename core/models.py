from contextvars import ContextVar

from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Q
from django.templatetags.static import static
from django.utils import timezone

from .bilingual import Bilingual
from .youtube import embed_url, validate_youtube


# A list only while a page is being read, so one page asks for the clinic's details once.
clinic_of_page = ContextVar('clinic_of_page', default=None)


class NoticeOfferQuerySet(models.QuerySet):
    def live(self, at=None):
        """Active items whose start/end window contains the given moment."""
        at = at or timezone.now()
        return self.filter(
            Q(start_date__isnull=True) | Q(start_date__lte=at),
            Q(end_date__isnull=True) | Q(end_date__gte=at),
            is_active=True,
        )


class NoticeOffer(Bilingual):
    """
    A notice, or an offer that changes prices.

    With a coupon code the discount applies when the customer enters the code.
    Without one it applies automatically to the chosen products or category.
    """
    BANGLA = ('title', 'content', 'badge_text')
    BADGE_TYPES = [
        ('OFFER', 'Special Offer (অফার)'),
        ('NOTICE', 'Clinic Notice (বিজ্ঞপ্তি)'),
        ('CAMP', 'Free Health Camp (ক্যাম্প)'),
        ('EMERGENCY', 'Emergency Alert (জরুরী সতর্কতা)'),
    ]

    title = models.CharField(max_length=255)
    content = models.TextField(help_text="Detailed message or offer details")
    badge_text = models.CharField(max_length=50, default="HOT OFFER")
    badge_type = models.CharField(max_length=20, choices=BADGE_TYPES, default='OFFER')
    is_marquee = models.BooleanField(default=True, help_text="Show in the top moving announcement ticker")
    is_banner = models.BooleanField(default=True, help_text="Show in the hero offer cards")
    discount_code = models.CharField(max_length=50, blank=True, null=True, help_text="e.g. VETCARE20")
    discount_percentage = models.PositiveIntegerField(
        blank=True, null=True, validators=[MinValueValidator(1), MaxValueValidator(100)], help_text="e.g. 15 for 15% off")
    link_url = models.CharField(max_length=255, blank=True, null=True, default="/shop/")
    is_active = models.BooleanField(default=True)
    priority = models.IntegerField(default=0, help_text="Higher priority items appear first")
    start_date = models.DateTimeField(null=True, blank=True)
    end_date = models.DateTimeField(null=True, blank=True)
    image = models.ImageField(upload_to='offers/', blank=True, null=True)
    video_url = models.URLField(blank=True, default='', validators=[validate_youtube], help_text="YouTube link (optional)")
    discount_amount = models.DecimalField(
        max_digits=10, decimal_places=2, null=True, blank=True, validators=[MinValueValidator(1)],
        help_text="Fixed amount off in BDT")
    offer_price = models.DecimalField(
        max_digits=10, decimal_places=2, null=True, blank=True, validators=[MinValueValidator(1)],
        help_text="Special price in BDT for each selected product")
    min_order_amount = models.DecimalField(
        max_digits=10, decimal_places=2, default=0, validators=[MinValueValidator(0)],
        help_text="Coupon works only when the eligible items reach this amount")
    products = models.ManyToManyField('shop.Product', blank=True, related_name='offers')
    category = models.ForeignKey(
        'shop.Category', on_delete=models.SET_NULL, null=True, blank=True, related_name='offers')
    created_at = models.DateTimeField(auto_now_add=True)

    objects = NoticeOfferQuerySet.as_manager()

    class Meta:
        ordering = ['-priority', '-created_at']

    def clean(self):
        kinds = [v for v in (self.discount_percentage, self.discount_amount, self.offer_price) if v]
        if len(kinds) > 1:
            raise ValidationError('Choose only one: percentage, amount off, or offer price.')
        if self.start_date and self.end_date and self.end_date <= self.start_date:
            raise ValidationError({'end_date': 'The end must be after the start.'})
        if self.discount_code:
            self.discount_code = self.discount_code.strip().upper()
            clash = NoticeOffer.objects.filter(discount_code__iexact=self.discount_code).exclude(pk=self.pk)
            if clash.exists():
                raise ValidationError({'discount_code': 'Another offer already uses this code.'})
            if self.offer_price:
                raise ValidationError({'offer_price': 'An offer price cannot be combined with a coupon code.'})
            if not kinds:
                raise ValidationError({'discount_code': 'Set a percentage or amount for this code.'})

    @property
    def schedule_state(self):
        now = timezone.now()
        if not self.is_active:
            return 'off'
        if self.start_date and self.start_date > now:
            return 'upcoming'
        if self.end_date and self.end_date < now:
            return 'ended'
        return 'live'

    @property
    def youtube_embed(self):
        return embed_url(self.video_url)

    def __str__(self):
        return f"[{self.badge_text}] {self.title}"


class ClinicInfo(Bilingual):
    BANGLA = ('clinic_name', 'tagline', 'doctor_name', 'doctor_degrees', 'doctor_designation', 'doctor_institution',
              'chamber_address', 'clinic_physical_address', 'operating_hours', 'booking_note')

    clinic_name = models.CharField(max_length=200, default="Professor's Vet & Pet Care")
    tagline = models.CharField(max_length=255, default="Expert Veterinary Medicine, Surgery & Premium Pet Care in Rajshahi")
    doctor_name = models.CharField(max_length=200, default="Dr. Abdulla Al Mamun Bhuyan")
    doctor_degrees = models.CharField(max_length=255, default="DVM, MS (BAU), Dr.sc.hum (Germany)")
    doctor_photo = models.ImageField(upload_to='clinic/', blank=True, null=True)
    doctor_designation = models.CharField(
        max_length=255, 
        default="Associate Professor, Department of Veterinary and Animal Sciences"
    )
    doctor_institution = models.CharField(
        max_length=255, 
        default="University of Rajshahi, Rajshahi-6205, Bangladesh"
    )
    cell_number = models.CharField(max_length=50, default="+8801316254500")
    email = models.EmailField(default="bhuyan@ru.ac.bd")
    chamber_address = models.TextField(
        default="Department of Veterinary and Animal Sciences, University of Rajshahi, Rajshahi-6205, Bangladesh."
    )
    clinic_physical_address = models.TextField(
        default="138 Debishing Para, Madrashar More, Rajshahi"
    )
    map_latitude = models.DecimalField(max_digits=18, decimal_places=15, default=24.367926395092578)
    map_longitude = models.DecimalField(max_digits=18, decimal_places=15, default=88.62464757770542)
    map_satellite_embed_url = models.TextField(
        default="https://maps.google.com/maps?q=24.367926395092578,88.62464757770542+(Professor's+Vet+%26+Pet+Care)&t=k&z=18&ie=UTF8&iwloc=&output=embed"
    )
    operating_hours = models.CharField(max_length=255, default="Sat - Thu: 04:00 PM - 09:30 PM | Friday: 10:00 AM - 08:00 PM")
    emergency_contact = models.CharField(max_length=50, default="+8801316254500")
    delivery_fee = models.DecimalField(max_digits=8, decimal_places=2, default=60, validators=[MinValueValidator(0)])
    consultation_fee = models.DecimalField(max_digits=8, decimal_places=2, default=500, validators=[MinValueValidator(0)])

    # Booking settings
    booking_open = models.BooleanField(default=True)
    surgery_booking_open = models.BooleanField(default=True)
    booking_days_ahead = models.PositiveIntegerField(default=90, validators=[MinValueValidator(1), MaxValueValidator(365)])
    contact_required = models.BooleanField(default=True, help_text='Every booking needs a phone or WhatsApp number')
    booking_note = models.CharField(max_length=255, blank=True, default='')
    show_results = models.BooleanField(default=False)
    reminders_on = models.BooleanField(default=True, help_text='Remind owners about vaccines, next visits and bookings')
    reminders_sent_on = models.DateField(null=True, blank=True, editable=False)
    facebook_url = models.URLField(blank=True, default='https://web.facebook.com/pvpc.rajshahi')

    @property
    def doctor_photo_url(self):
        return self.doctor_photo.url if self.doctor_photo else static('images/doctor.jpg')

    @classmethod
    def current(cls):
        kept = clinic_of_page.get()
        if kept:
            return kept[0]
        clinic = cls.objects.order_by('id').first() or cls()
        if kept is not None:
            kept.append(clinic)
        return clinic

    def __str__(self):
        return self.clinic_name


class DemoItem(models.Model):
    """Remembers which records core/demo.py made, so that exactly those can be removed again."""
    model = models.CharField(max_length=60)  # "shop.product"
    item = models.PositiveBigIntegerField()
    file = models.CharField(max_length=255, blank=True, default='')  # model "file": "default:demo/dog.webp"

    class Meta:
        constraints = [models.UniqueConstraint(fields=['model', 'item'], name='one_mark_per_demo_item')]

    def __str__(self):
        return f'{self.model} {self.item}'
