from django import forms
from django.urls import reverse_lazy
from django.utils.html import format_html

from oscar.forms.widgets import MultipleRemoteSelect, RemoteSelect


class ProductSelect(RemoteSelect):
    # Implemented as separate class instead of just calling
    # AjaxSelect(data_url=...) for overridability and backwards compatibility
    lookup_url = reverse_lazy("dashboard:catalogue-product-lookup")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.attrs["class"] = "select2 product-select"


class ProductSelectMultiple(MultipleRemoteSelect):
    # Implemented as separate class instead of just calling
    # AjaxSelect(data_url=...) for overridability and backwards compatibility
    lookup_url = reverse_lazy("dashboard:catalogue-product-lookup")


class VariantAxesWidget(forms.SelectMultiple):
    """
    A multiple select that also posts a marker. A browser posts nothing for a
    select without a selection, which is the same as a form that has no select:
    the marker tells them apart.
    """

    def marker_name(self, name):
        return "%s-submitted" % name

    def render(self, name, value, attrs=None, renderer=None):
        return format_html(
            '{}<input type="hidden" name="{}" value="1">',
            super().render(name, value, attrs, renderer),
            self.marker_name(name),
        )

    def value_omitted_from_data(self, data, files, name):
        return name not in data and self.marker_name(name) not in data
