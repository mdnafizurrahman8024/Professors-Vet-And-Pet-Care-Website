from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.conf import settings
from accounts.models import Pet
from core.bilingual import Bilingual
from core.storages import private_storage
import uuid
import datetime

KIND_CHOICES = [('VISIT', 'Visit (সাধারণ ভিজিট)'), ('SURGERY', 'Surgery (সার্জারি)')]


class Service(Bilingual):
    """Something people can book. Surgery has its own hours and takes much longer than a visit."""
    BANGLA = ('note',)  # the name has its own column

    name = models.CharField(max_length=100, unique=True)
    name_bn = models.CharField(max_length=100, blank=True)
    kind = models.CharField(max_length=10, choices=KIND_CHOICES, default='VISIT')
    note = models.CharField(max_length=255, blank=True, help_text='Shown when someone picks it, such as "No food for 8 hours before"')
    minutes = models.PositiveIntegerField(null=True, blank=True, validators=[MinValueValidator(5), MaxValueValidator(720)])
    fee = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True, validators=[MinValueValidator(0)])
    is_active = models.BooleanField(default=True)
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ['-kind', 'sort_order', 'name']

    @property
    def label(self):
        return f'{self.name} ({self.name_bn})' if self.name_bn else self.name

    def __str__(self):
        return self.name


class DoctorSchedule(models.Model):
    DAY_CHOICES = [
        (5, 'Saturday (শনিবার)'),
        (6, 'Sunday (রবিবার)'),
        (0, 'Monday (সোমবার)'),
        (1, 'Tuesday (মঙ্গলবার)'),
        (2, 'Wednesday (বুধবার)'),
        (3, 'Thursday (বৃহস্পতিবার)'),
        (4, 'Friday (শুক্রবার)'),
    ]

    kind = models.CharField(max_length=10, choices=KIND_CHOICES, default='VISIT')
    day_of_week = models.IntegerField(choices=DAY_CHOICES)
    is_available = models.BooleanField(default=True)
    start_time = models.TimeField(default="16:00")
    end_time = models.TimeField(default="21:30")
    slot_duration_minutes = models.PositiveIntegerField(default=20)
    max_patients_per_slot = models.PositiveIntegerField(default=1)
    notes = models.CharField(max_length=255, blank=True, default="Standard Chamber Hours")

    class Meta:
        ordering = ['-kind', 'day_of_week']
        constraints = [models.UniqueConstraint(fields=['kind', 'day_of_week'], name='one_schedule_per_day')]

    def __str__(self):
        day_name = dict(self.DAY_CHOICES).get(self.day_of_week, str(self.day_of_week))
        status = "Active" if self.is_available else "Off-Day"
        return f"{day_name} ({self.start_time.strftime('%I:%M %p')} - {self.end_time.strftime('%I:%M %p')}) - [{status}]"


class ClosedDate(Bilingual):
    """A day the chamber is closed, on top of the weekly schedule."""
    BANGLA = ('reason',)

    date = models.DateField(unique=True)
    reason = models.CharField(max_length=150, blank=True)

    class Meta:
        ordering = ['date']

    def __str__(self):
        return f"{self.date} {self.reason}".strip()


class Appointment(models.Model):
    ACTIVE_STATUSES = ('PENDING', 'CONFIRMED', 'IN_PROGRESS')
    PAYMENT_STATUS_CHOICES = [
        ('UNPAID', 'Unpaid (অপরিশোধিত)'),
        ('SUBMITTED', 'Payment being checked (যাচাই চলছে)'),
        ('REJECTED', 'Payment not found (পেমেন্ট পাওয়া যায়নি)'),
        ('PAID', 'Paid (পরিশোধিত)'),
        ('REFUNDED', 'Refunded (ফেরত)'),
    ]

    STATUS_CHOICES = [
        ('PENDING', 'Pending Confirmation (অপেক্ষমাণ)'),
        ('CONFIRMED', 'Confirmed (নিশ্চিত)'),
        ('IN_PROGRESS', 'In Progress (চলমান)'),
        ('COMPLETED', 'Completed (সম্পন্ন)'),
        ('CANCELLED', 'Cancelled (বাতিল)'),
    ]

    GENDER_CHOICES = [('Male', 'Male (পুরুষ)'), ('Female', 'Female (মহিলা)')]
    VACCINATED_CHOICES = [('YES', 'All vaccines (সব টিকা)'), ('PARTLY', 'Some vaccines (কিছু টিকা)'),
                          ('NO', 'No vaccine (একটিও না)')]
    OUTCOME_CHOICES = [
        ('RECOVERED', 'Recovered (সুস্থ)'), ('IMPROVING', 'Improving (উন্নতি হচ্ছে)'),
        ('SAME', 'No change (একই আছে)'), ('REFERRED', 'Referred elsewhere (অন্যত্র পাঠানো)'),
        ('DIED', 'Died (মারা গেছে)'),
    ]

    SOURCE_CHOICES = [('WEB', 'Website'), ('APP', 'App'), ('CLINIC', 'At the clinic')]

    booking_id = models.CharField(max_length=20, unique=True, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, 
        on_delete=models.SET_NULL, 
        null=True, 
        blank=True, 
        related_name='appointments'
    )
    pet = models.ForeignKey(
        'accounts.Pet', 
        on_delete=models.SET_NULL, 
        null=True, 
        blank=True, 
        related_name='appointments'
    )
    
    # Patient & Owner details. Everything about the owner is optional.
    owner_name = models.CharField(max_length=150, blank=True, default='')
    owner_phone = models.CharField(max_length=20, blank=True, default='')
    owner_email = models.EmailField(blank=True, null=True)
    owner_address = models.CharField(max_length=255, blank=True, null=True)
    
    pet_name = models.CharField(max_length=100)
    pet_species = models.CharField(max_length=50, default='Dog')
    pet_breed = models.CharField(max_length=100, blank=True, null=True)
    breed_type = models.CharField(max_length=10, choices=Pet.BREED_TYPES, blank=True, default='')
    pet_age = models.CharField(max_length=50, blank=True, null=True)
    
    kind = models.CharField(max_length=10, choices=KIND_CHOICES, default='VISIT')
    service_type = models.CharField(max_length=150)
    duration_minutes = models.PositiveIntegerField(default=20)
    appointment_date = models.DateField()
    appointment_time = models.TimeField()
    symptoms = models.TextField(help_text="Describe symptoms or reasons for visit")
    
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='PENDING')
    diagnosis = models.CharField(max_length=120, blank=True, default='', help_text='Disease or problem found')
    doctor_advice = models.TextField(blank=True, null=True)
    prescribed_medicines = models.TextField(blank=True, null=True)
    is_paid = models.BooleanField(default=False)
    consultation_fee = models.DecimalField(max_digits=8, decimal_places=2, default=500.00)
    payment_method = models.CharField(max_length=20, default='COD')
    payment_status = models.CharField(max_length=20, choices=PAYMENT_STATUS_CHOICES, default='UNPAID')
    transaction_id = models.CharField(max_length=100, blank=True, default='')
    cancel_reason = models.CharField(max_length=255, blank=True, default='')

    # Another time the clinic offers. It stays held for this owner until they answer.
    offered_date = models.DateField(null=True, blank=True)
    offered_time = models.TimeField(null=True, blank=True)
    offered_note = models.CharField(max_length=500, blank=True, default='')

    # What the doctor measured and what happened. Useful for the owner now and for research later.
    pet_gender = models.CharField(max_length=20, choices=GENDER_CHOICES, blank=True, default='')
    weight_kg = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    temperature_c = models.DecimalField(max_digits=4, decimal_places=1, null=True, blank=True)
    vaccinated = models.CharField(max_length=10, choices=VACCINATED_CHOICES, blank=True, default='')
    tests = models.TextField(blank=True, default='', help_text='Lab tests and what they showed')
    outcome = models.CharField(max_length=20, choices=OUTCOME_CHOICES, blank=True, default='')
    follow_up_date = models.DateField(null=True, blank=True)
    research_ok = models.BooleanField(default=False, help_text='The owner agreed that this record may be used for research, without names')
    # The day a reminder was sent for, so nobody is reminded twice and a new date is reminded again.
    reminded_visit = models.DateField(null=True, blank=True, editable=False)
    reminded_follow_up = models.DateField(null=True, blank=True, editable=False)
    source = models.CharField(max_length=10, choices=SOURCE_CHOICES, default='WEB', editable=False)
    
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-appointment_date', '-appointment_time']

    def save(self, *args, **kwargs):
        if not self.booking_id:
            # Generate unique reference APT-YYMM-XXXX
            today_str = datetime.date.today().strftime('%y%m')
            random_code = uuid.uuid4().hex[:5].upper()
            self.booking_id = f"APT-{today_str}-{random_code}"
        self.is_paid = self.payment_status == 'PAID'
        if kwargs.get('update_fields') is not None:
            kwargs['update_fields'] = {*kwargs['update_fields'], 'is_paid'}
        super().save(*args, **kwargs)

    @property
    def starts(self):
        return datetime.datetime.combine(self.appointment_date, self.appointment_time)

    @property
    def ends(self):
        return self.starts + datetime.timedelta(minutes=self.duration_minutes)

    @property
    def offer(self):
        """The start the clinic offers instead, or None when there is nothing left to answer."""
        from django.utils import timezone
        if not (self.offered_date and self.offered_time) or self.status not in ('PENDING', 'CONFIRMED'):
            return None
        starts = datetime.datetime.combine(self.offered_date, self.offered_time)
        return starts if starts > timezone.localtime().replace(tzinfo=None) else None

    @property
    def can_change(self):
        from django.utils import timezone
        return self.status in ('PENDING', 'CONFIRMED') and self.starts > timezone.localtime().replace(tzinfo=None)

    def __str__(self):
        return f"[{self.booking_id}] {self.pet_name} ({self.owner_name}) - {self.appointment_date} {self.appointment_time.strftime('%I:%M %p')}"


class Vaccine(models.Model):
    """One vaccine a pet got, and when the next dose is due. Staff add it, or the owner writes down an old one."""
    # name, the animals it is for (empty means all), days until the next one. The doctor can change every date.
    USUAL = [
        ('Rabies', (), 365), ('DHPPi', ('Dog',), 365), ('Leptospirosis', ('Dog',), 365), ('Coronavirus', ('Dog',), 365),
        ('Kennel cough', ('Dog',), 365), ('Cat flu (FVRCP)', ('Cat',), 365), ('Feline leukaemia', ('Cat',), 365),
        ('Deworming', (), 90), ('Tick and flea', (), 30),
    ]
    NOT_VACCINES = ('Deworming', 'Tick and flea')  # given on the same list, but "fully vaccinated" does not depend on them
    COMMON = [name for name, _, _ in USUAL]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, null=True, blank=True, related_name='vaccines')
    pet = models.ForeignKey('accounts.Pet', on_delete=models.CASCADE, null=True, blank=True, related_name='vaccines')
    visit = models.ForeignKey(Appointment, on_delete=models.CASCADE, null=True, blank=True, related_name='vaccines')
    pet_name = models.CharField(max_length=100)
    name = models.CharField(max_length=100)
    given_on = models.DateField(null=True, blank=True)
    next_due = models.DateField(null=True, blank=True, db_index=True)
    by_clinic = models.BooleanField(default=False)
    reminded_for = models.DateField(null=True, blank=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-given_on', '-id']

    def __str__(self):
        return f'{self.pet_name}: {self.name}'


class PrescriptionPhoto(models.Model):
    """The paper the doctor wrote, photographed or scanned. Opened by a signed link only."""
    visit = models.ForeignKey(Appointment, on_delete=models.CASCADE, related_name='prescriptions')
    file = models.FileField(upload_to='prescriptions/', storage=private_storage)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['id']

    @property
    def is_pdf(self):
        return self.file.name.lower().endswith('.pdf')

    def __str__(self):
        return f'{self.visit_id}: {self.file.name}'


class RecoveryUpdate(models.Model):
    """How the pet is doing some days after the visit."""
    visit = models.ForeignKey(Appointment, on_delete=models.CASCADE, related_name='updates')
    day = models.DateField()
    outcome = models.CharField(max_length=20, choices=Appointment.OUTCOME_CHOICES, blank=True, default='')
    note = models.TextField(blank=True, default='')
    photo = models.ImageField(upload_to='recovery/', storage=private_storage, blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-day', '-id']

    def __str__(self):
        return f'{self.visit_id}: {self.day} {self.outcome}'
