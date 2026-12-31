from django.db import models
from django.utils import timezone

from core.bilingual import Bilingual
from core.youtube import embed_url, thumbnail_url, validate_youtube
from shop.models import unique_slug

class SurgeryCategory(Bilingual):
    BANGLA = ('name', 'description')

    name = models.CharField(max_length=100)
    slug = models.SlugField(unique=True, blank=True)
    description = models.TextField(blank=True)
    icon_name = models.CharField(max_length=50, default="activity")

    class Meta:
        verbose_name_plural = "Surgery Categories"
        ordering = ['id']

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = unique_slug(SurgeryCategory, self.name, self.pk)
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class SurgeryCase(Bilingual):
    BANGLA = ('title', 'pet_name', 'pet_breed', 'chief_surgeon', 'case_summary', 'procedure_details', 'recovery_outcome',
              'outcome')

    title = models.CharField(max_length=200, help_text="Case Title (e.g. Femur Fracture Fixation in 2-Year-Old German Shepherd)")
    category = models.ForeignKey(SurgeryCategory, on_delete=models.PROTECT, related_name='cases')
    pet_name = models.CharField(max_length=100, blank=True, default='')
    pet_species = models.CharField(max_length=50, blank=True, default='')
    pet_breed = models.CharField(max_length=100, blank=True)
    chief_surgeon = models.CharField(max_length=150, default="Dr. Abdulla Al Mamun Bhuyan")
    
    case_summary = models.TextField(blank=True, default='', help_text="Diagnosis and initial clinical presentation")
    procedure_details = models.TextField(blank=True, default='', help_text="Surgical intervention and clinical procedure undertaken")
    recovery_outcome = models.TextField(blank=True, default='', help_text="Post-operative care and recovery outcome")
    outcome = models.CharField(max_length=100, blank=True, default='')
    
    # Media
    primary_image = models.ImageField(upload_to='gallery/primary/', help_text="Main surgery display image", blank=True, null=True)
    before_image = models.ImageField(upload_to='gallery/before/', blank=True, null=True, help_text="Pre-treatment condition")
    after_image = models.ImageField(upload_to='gallery/after/', blank=True, null=True, help_text="Post-treatment condition")
    video_url = models.URLField(blank=True, null=True, validators=[validate_youtube], help_text="YouTube link")
    
    treatment_date = models.DateField(default=timezone.localdate)
    is_featured = models.BooleanField(default=False, help_text="Highlight on homepage showcase")
    is_published = models.BooleanField(default=True)
    view_count = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-is_featured', '-treatment_date', '-created_at']

    @property
    def youtube_embed(self):
        return embed_url(self.video_url)

    @property
    def cover(self):
        """Web address of the picture to show in lists: a photo, or the video's own picture."""
        photo = self.primary_image or self.after_image or self.before_image
        return photo.url if photo else thumbnail_url(self.video_url)

    def __str__(self):
        return f"{self.title} ({self.pet_species}) - {self.category.name}"
