from django import template
from django_tables2.templatetags import django_tables2

register = template.Library()

querystring_tag = getattr(
    django_tables2, "querystring_replace", None
)

if querystring_tag is None:
    querystring_tag = django_tables2.querystring

register.tag("querystring_replace", querystring_tag)
