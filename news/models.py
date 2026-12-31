from django.db import models
from django.utils import timezone

from core.bilingual import Bilingual
from core.youtube import embed_url, thumbnail_url, validate_youtube


class NewsPostQuerySet(models.QuerySet):
    def visible(self):
        return self.filter(is_published=True, published_at__lte=timezone.now())


class NewsPost(Bilingual):
    BANGLA = ('title', 'summary', 'body')
    KIND_CHOICES = [
        ('NEWS', 'News (খবর)'),
        ('UPDATE', 'Clinic update (আপডেট)'),
        ('TIP', 'Pet care tip (পরামর্শ)'),
        ('VIDEO', 'Video (ভিডিও)'),
    ]

    title = models.CharField(max_length=200)
    kind = models.CharField(max_length=10, choices=KIND_CHOICES, default='NEWS')
    summary = models.CharField(max_length=255, help_text="One or two lines shown in the list")
    body = models.TextField(blank=True)
    image = models.ImageField(upload_to='news/', blank=True, null=True)
    video_url = models.URLField(blank=True, default='', validators=[validate_youtube], help_text="YouTube link (optional)")
    is_published = models.BooleanField(default=True)
    published_at = models.DateTimeField(default=timezone.now, help_text="Set a future time to schedule it")
    created_at = models.DateTimeField(auto_now_add=True)

    objects = NewsPostQuerySet.as_manager()

    class Meta:
        ordering = ['-published_at', '-id']

    def __str__(self):
        return self.title

    @property
    def youtube_embed(self):
        return embed_url(self.video_url)

    @property
    def cover_url(self):
        return self.image.url if self.image else thumbnail_url(self.video_url)
