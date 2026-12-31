from django.contrib import admin

from .models import NewsPost


@admin.register(NewsPost)
class NewsPostAdmin(admin.ModelAdmin):
    list_display = ('title', 'kind', 'is_published', 'published_at')
    list_editable = ('is_published',)
    list_filter = ('kind', 'is_published')
    search_fields = ('title', 'summary', 'body')
