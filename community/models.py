from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Avg, Count, Exists, OuterRef

from accounts.models import Pet

STARS = [MinValueValidator(1), MaxValueValidator(5)]


class ReviewQuerySet(models.QuerySet):
    def public(self):
        return self.filter(status='APPROVED')

    def for_reader(self, user):
        """Adds how many people found each review helpful, and whether this reader is one of them."""
        items = self.select_related('user').annotate(like_count=Count('likes')).order_by('-created_at', '-id')
        if user and user.is_authenticated:
            return items.annotate(liked=Exists(Review.likes.through.objects.filter(
                review_id=OuterRef('pk'), customuser_id=user.pk)))
        return items.annotate(liked=models.Value(False, output_field=models.BooleanField()))

    def summary(self):
        numbers = self.aggregate(count=Count('id'), helped=Avg('helped'), treatment=Avg('treatment'), service=Avg('service'))
        return {k: v if k == 'count' else round(v or 0, 1) for k, v in numbers.items()}


class Review(models.Model):
    """An owner's story: the pet, what was wrong, how much it helped, and how the clinic was."""
    STATUS_CHOICES = [('PENDING', 'Waiting for approval'), ('APPROVED', 'Visible to everyone'), ('HIDDEN', 'Hidden')]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='reviews')
    pet_name = models.CharField(max_length=100)
    pet_species = models.CharField(max_length=50, default='Dog')
    photo = models.ImageField(upload_to='reviews/', blank=True, null=True)
    problem = models.CharField(max_length=255)
    story = models.TextField(blank=True, default='')
    helped = models.PositiveSmallIntegerField(validators=STARS)
    treatment = models.PositiveSmallIntegerField(validators=STARS)
    service = models.PositiveSmallIntegerField(validators=STARS)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='PENDING', db_index=True)
    reply = models.TextField(blank=True, default='')
    likes = models.ManyToManyField(settings.AUTH_USER_MODEL, blank=True, related_name='liked_reviews')
    created_at = models.DateTimeField(auto_now_add=True)

    objects = ReviewQuerySet.as_manager()

    class Meta:
        ordering = ['-created_at']

    @property
    def author(self):
        """First name and initial only, so nobody's full name is published."""
        first, last = self.user.first_name.strip(), self.user.last_name.strip()
        return f'{first} {last[0]}.' if first and last else first or 'Pet owner'

    @property
    def species_label(self):
        return dict(Pet.SPECIES_CHOICES).get(self.pet_species, self.pet_species)

    def __str__(self):
        return f'{self.pet_name}: {self.problem}'
