from django import template
from django.template import Context
from django.test import RequestFactory, TestCase


class TestQuerystringTags(TestCase):
    def test_querystring_replace(self):
        request = RequestFactory().get("/?page=2&search=books")

        tmpl = template.Template(
            '{% load querystring_tags %}'
            '{% querystring_replace "page"=3 %}'
        )

        output = tmpl.render(Context({"request": request}))

        self.assertEqual(output, "?page=3&amp;search=books")