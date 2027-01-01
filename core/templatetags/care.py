"""Signed links to the private photos of a visit."""
from django import template

from appointments import care

register = template.Library()
register.filter('file_url', care.file_url)
