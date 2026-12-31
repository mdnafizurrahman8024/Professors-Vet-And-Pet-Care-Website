"""Stored text in two languages. English stays in the normal columns, Bangla in one JSON column."""
from django.db import models

from .bangla import is_bangla


class _Shown:
    """obj.tr.title is the Bangla title on a Bangla page when there is one, otherwise the normal title."""

    def __init__(self, obj):
        self._obj = obj

    def __getattr__(self, name):
        return (is_bangla() and self._obj.bangla.get(name)) or getattr(self._obj, name)


class Bilingual(models.Model):
    BANGLA = ()  # the fields that can have a Bangla version

    bangla = models.JSONField(default=dict, blank=True, editable=False)

    class Meta:
        abstract = True

    @property
    def tr(self):
        return _Shown(self)


def keep_bangla(obj_or_model, given, before=None):
    """Only the known fields, cut to the length of the English column. Empty means: show the English text."""
    kept = dict(before or {})
    for name in obj_or_model.BANGLA:
        if name in given:
            limit = obj_or_model._meta.get_field(name).max_length
            text = str(given[name] or '').strip()[:limit or 20000]
            kept.pop(name, None)
            if text:
                kept[name] = text
    return kept
