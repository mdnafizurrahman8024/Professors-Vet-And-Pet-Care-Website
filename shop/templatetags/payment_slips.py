from django import template

from shop.slips import slip_url

register = template.Library()
register.filter('slip_url', slip_url)
