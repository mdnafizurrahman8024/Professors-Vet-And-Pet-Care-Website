from django import template

from core.search import page_tags

register = template.Library()
register.inclusion_tag('core/_search.html', takes_context=True, name='search_tags')(page_tags)
