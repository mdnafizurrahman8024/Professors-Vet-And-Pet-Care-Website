from django.db import models
from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.utils.translation import gettext_lazy as _

class CustomUserManager(BaseUserManager):
    """Custom user manager supporting email/phone registration and authentication"""
    def create_user(self, email=None, phone=None, password=None, **extra_fields):
        if not email and not phone:
            raise ValueError(_("Either email or phone must be provided."))
        if email:
            email = self.normalize_email(email)
        
        # Ensure a username is assigned if not provided
        if not extra_fields.get('username'):
            base = (email.split('@')[0] if email else f"user_{phone}")[:140]
            username, n = base, 2
            while self.filter(username__iexact=username).exists():
                username, n = f'{base}{n}', n + 1
            extra_fields['username'] = username
            
        user = self.model(email=email, phone=phone, **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, email, password=None, **extra_fields):
        extra_fields.setdefault('is_staff', True)
        extra_fields.setdefault('is_superuser', True)
        extra_fields.setdefault('is_active', True)

        if extra_fields.get('is_staff') is not True:
            raise ValueError(_('Superuser must have is_staff=True.'))
        if extra_fields.get('is_superuser') is not True:
            raise ValueError(_('Superuser must have is_superuser=True.'))

        return self.create_user(email=email, password=password, **extra_fields)


class CustomUser(AbstractUser):
    email = models.EmailField(_('email address'), unique=True, null=True, blank=True)
    phone = models.CharField(max_length=20, unique=True, null=True, blank=True)
    address = models.TextField(blank=True, null=True)
    city = models.CharField(max_length=100, default='Rajshahi')
    avatar = models.ImageField(upload_to='avatars/', blank=True, null=True)
    is_verified = models.BooleanField(default=False)
    research_ok = models.BooleanField(default=False, help_text='The owner lets the clinic use treatment data without names for research')
    reminders_on = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = CustomUserManager()

    def save(self, *args, **kwargs):
        # Django's own forms turn a missing email into '', and only one account could have that.
        self.email, self.phone = self.email or None, self.phone or None
        super().save(*args, **kwargs)

    def __str__(self):
        return self.get_full_name() or self.email or self.phone or self.username


class EmailCode(models.Model):
    """A one-time code sent by email, or read out by the clinic. Only a digest is stored, never the code."""
    PURPOSES = [('LOGIN', 'Log in'), ('RESET', 'New password'), ('VERIFY', 'Confirm email'), ('CLINIC', 'New password, by phone')]

    user = models.ForeignKey(CustomUser, on_delete=models.CASCADE, related_name='email_codes')
    purpose = models.CharField(max_length=10, choices=PURPOSES)
    digest = models.CharField(max_length=64)
    tries = models.PositiveSmallIntegerField(default=0)
    used = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)


class Pet(models.Model):
    SPECIES_CHOICES = [
        ('Dog', 'Dog (কুকুর)'),
        ('Cat', 'Cat (বিড়াল)'),
        ('Bird', 'Bird (পাখি)'),
        ('Rabbit', 'Rabbit (খরগোশ)'),
        ('Fish', 'Fish (মাছ)'),
        ('Other', 'Other (অন্যান্য)'),
    ]

    GENDER_CHOICES = [
        ('Male', 'Male (পুরুষ)'),
        ('Female', 'Female (মহিলা)'),
        ('Unknown', 'Unknown (অজ্ঞাত)'),
    ]

    BREED_TYPES = [
        ('LOCAL', 'Deshi, local (দেশি)'),
        ('CROSS', 'Cross (ক্রস)'),
        ('EXOTIC', 'Exotic, foreign (বিদেশি)'),
    ]

    owner = models.ForeignKey(CustomUser, on_delete=models.CASCADE, related_name='pets')
    name = models.CharField(max_length=100)
    species = models.CharField(max_length=50, choices=SPECIES_CHOICES, default='Dog')
    breed = models.CharField(max_length=100, blank=True, null=True)
    breed_type = models.CharField(max_length=10, choices=BREED_TYPES, blank=True, default='')
    gender = models.CharField(max_length=20, choices=GENDER_CHOICES, default='Unknown')
    age_years = models.PositiveIntegerField(default=0)
    age_months = models.PositiveIntegerField(default=0)
    weight_kg = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    microchip_id = models.CharField(max_length=100, blank=True, null=True)
    medical_history = models.TextField(blank=True, null=True)
    photo = models.ImageField(upload_to='pets/', blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.name} ({self.species}) - Owner: {self.owner.get_full_name() or self.owner.username}"
