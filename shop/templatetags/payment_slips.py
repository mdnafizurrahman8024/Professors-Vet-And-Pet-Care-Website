from django import template

from appointments.prescription import prescription_url
from shop.slips import slip_url

register = template.Library()
register.filter('slip_url', slip_url)
register.filter('prescription_url', prescription_url)
