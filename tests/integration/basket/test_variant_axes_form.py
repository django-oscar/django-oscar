import datetime
import decimal
import json
import re
from html import unescape

from django.conf import settings
from django.forms import RadioSelect
from django.test import TestCase, override_settings
from django.utils.translation import gettext_lazy

from oscar.apps.basket import forms
from oscar.test import factories

from tests.integration.catalogue.test_variant_axes import (
    create_entity_parent,
    create_option_parent,
    create_parent_with_children,
)


class TestAddToBasketFormWithVariantAxes(TestCase):
    def setUp(self):
        self.basket = factories.BasketFactory()
        self.parent, self.attributes, self.children = create_parent_with_children(
            ["colour", "size"],
            [
                {"colour": "red", "size": "S"},
                {"colour": "red", "size": "L"},
                {"colour": "blue", "size": "S"},
            ],
        )

    def get_form(self, data=None):
        return forms.AddToBasketForm(basket=self.basket, product=self.parent, data=data)

    def test_one_select_per_axis(self):
        form = self.get_form()

        self.assertEqual(
            [name for name in form.fields if name.startswith("variant_")],
            ["variant_colour", "variant_size"],
        )
        self.assertEqual(form.fields["variant_colour"].label, "Colour")
        self.assertEqual(
            [value for value, _label in form.fields["variant_colour"].choices],
            ["", "blue", "red"],
        )
        self.assertEqual(
            [value for value, _label in form.fields["variant_size"].choices],
            ["", "L", "S"],
        )
        self.assertFalse(form.fields["child_id"].required)

    def test_selection_is_resolved_to_a_child(self):
        form = self.get_form(
            {"quantity": 1, "variant_colour": "blue", "variant_size": "S"}
        )

        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.product, self.children[2])
        self.assertEqual(form.cleaned_data["child_id"], self.children[2].id)

    def test_incomplete_selection_is_invalid(self):
        form = self.get_form({"quantity": 1, "variant_colour": "red"})

        self.assertFalse(form.is_valid())
        self.assertIn("variant_size", form.errors)
        self.assertNotIn("variant_colour", form.errors)

    def test_combination_without_a_child_is_invalid(self):
        form = self.get_form(
            {"quantity": 1, "variant_colour": "blue", "variant_size": "L"}
        )

        self.assertFalse(form.is_valid())
        self.assertIn("not available", form.non_field_errors()[0])

    def test_value_that_is_not_a_choice_is_invalid(self):
        form = self.get_form(
            {"quantity": 1, "variant_colour": "green", "variant_size": "L"}
        )

        self.assertFalse(form.is_valid())
        self.assertIn("variant_colour", form.errors)

    def test_child_id_can_still_be_posted(self):
        form = self.get_form({"quantity": 1, "child_id": self.children[1].id})

        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.product, self.children[1])

    def test_child_of_another_parent_is_invalid(self):
        _other, _attributes, other_children = create_parent_with_children(
            ["size"], [{"size": "S"}]
        )
        form = self.get_form({"quantity": 1, "child_id": other_children[0].id})

        self.assertFalse(form.is_valid())
        self.assertEqual(form.errors["child_id"], ["Please select a valid product"])

    def test_value_is_disabled_when_all_its_children_are_unavailable(self):
        for child in self.children[:2]:
            child.stockrecords.update(num_in_stock=0)
        form = self.get_form()

        self.assertEqual(form.fields["variant_colour"].widget.disabled_values, {"red"})
        # "L" is only sold as red, so it is unavailable as well
        self.assertEqual(form.fields["variant_size"].widget.disabled_values, {"L"})

    def test_children_are_described_for_javascript(self):
        form = self.get_form()

        self.assertEqual(
            [axis["field"] for axis in form.variant_axes_data["axes"]],
            ["variant_colour", "variant_size"],
        )
        self.assertEqual(
            [
                (child["child_id"], child["values"], child["is_available_to_buy"])
                for child in form.variant_axes_data["children"]
            ],
            [
                (
                    self.children[0].id,
                    {"variant_colour": "red", "variant_size": "S"},
                    True,
                ),
                (
                    self.children[1].id,
                    {"variant_colour": "red", "variant_size": "L"},
                    True,
                ),
                (
                    self.children[2].id,
                    {"variant_colour": "blue", "variant_size": "S"},
                    True,
                ),
            ],
        )

    def test_unavailable_child_is_marked_in_the_data(self):
        self.children[1].stockrecords.update(num_in_stock=0)
        form = self.get_form()

        self.assertEqual(
            [
                child["is_available_to_buy"]
                for child in form.variant_axes_data["children"]
            ],
            [True, False, True],
        )

    def test_child_input_carries_the_data_and_loads_the_module(self):
        form = self.get_form()
        html = str(form["child_id"])

        self.assertIn('type="hidden"', html)
        self.assertIn('name="child_id"', html)
        match = re.search(r"data-variant-axes=\"([^\"]*)\"", html)
        self.assertEqual(json.loads(unescape(match.group(1))), form.variant_axes_data)
        self.assertEqual(html.count('<script type="module"'), 1)
        self.assertIn("oscar/js/oscar/variant_axes.js", html)

    def test_rendering_the_form_needs_no_template_support(self):
        # The data and the script come with the field, so any template that
        # renders the form fields has them
        html = self.get_form().as_p()

        self.assertIn("data-variant-axes=", html)
        self.assertIn("oscar/js/oscar/variant_axes.js", html)

    def test_no_variant_axes_data_without_axes(self):
        self.parent.variant_axis_links.all().delete()
        form = self.get_form()

        self.assertIsNone(form.variant_axes_data)
        self.assertNotIn("data-variant-axes", str(form["child_id"]))
        self.assertNotIn("<script", form.as_p())

    def test_invalid_axes_fall_back_to_the_single_child_select(self):
        self.children[2].attr.colour = "red"
        self.children[2].attr.save()  # same combination as the first child
        form = self.get_form()

        self.assertIsNone(form.variant_axes)
        self.assertNotIn("variant_colour", form.fields)
        self.assertEqual(len(form.fields["child_id"].choices), 3)

    def test_parent_without_axes_is_unchanged(self):
        self.parent.variant_axis_links.all().delete()
        form = self.get_form()

        self.assertIsNone(form.variant_axes)
        self.assertNotIn("variant_colour", form.fields)
        self.assertTrue(form.fields["child_id"].required)


class TestVariantAxisFieldsOfOptionAttributes(TestCase):
    def setUp(self):
        self.basket = factories.BasketFactory()
        self.parent, _attributes, self.options, self.children = create_option_parent(
            {"colour": ["Red", "Blue"], "size": ["Small", "Large"]},
            [
                {"colour": "Red", "size": "Small"},
                {"colour": "Red", "size": "Large"},
                {"colour": "Blue", "size": "Small"},
            ],
        )

    def get_form(self, data=None, **kwargs):
        return forms.AddToBasketForm(
            basket=self.basket, product=self.parent, data=data, **kwargs
        )

    def key(self, axis, label):
        return str(self.options[axis][label].pk)

    def test_choices_post_the_key_and_show_the_label_in_option_order(self):
        form = self.get_form()

        self.assertEqual(
            list(form.fields["variant_colour"].choices),
            [
                ("", "------"),
                (self.key("colour", "Red"), "Red"),
                (self.key("colour", "Blue"), "Blue"),
            ],
        )

    def test_selection_is_resolved_by_key(self):
        form = self.get_form(
            {
                "quantity": 1,
                "variant_colour": self.key("colour", "Blue"),
                "variant_size": self.key("size", "Small"),
            }
        )

        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.product, self.children[2])

    def test_the_label_is_not_a_valid_value(self):
        form = self.get_form(
            {"quantity": 1, "variant_colour": "Blue", "variant_size": "Small"}
        )

        self.assertFalse(form.is_valid())
        self.assertIn("variant_colour", form.errors)

    def test_renaming_an_option_changes_the_label_and_not_the_key(self):
        key = self.key("colour", "Blue")
        self.options["colour"]["Blue"].option = "Navy"
        self.options["colour"]["Blue"].save()
        form = self.get_form(
            {
                "quantity": 1,
                "variant_colour": key,
                "variant_size": self.key("size", "Small"),
            }
        )

        self.assertIn((key, "Navy"), list(form.fields["variant_colour"].choices))
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.product, self.children[2])

    def test_data_for_javascript(self):
        form = self.get_form()
        data = form.variant_axes_data

        self.assertEqual(
            data["axes"][0],
            {
                "field": "variant_colour",
                "name": "Colour",
                "values": [
                    {"key": self.key("colour", "Red"), "label": "Red"},
                    {"key": self.key("colour", "Blue"), "label": "Blue"},
                ],
            },
        )
        self.assertEqual(
            data["children"][2],
            {
                "child_id": self.children[2].id,
                "is_available_to_buy": True,
                "values": {
                    "variant_colour": self.key("colour", "Blue"),
                    "variant_size": self.key("size", "Small"),
                },
            },
        )

    def test_a_form_can_add_data_for_every_child(self):
        class PricedForm(forms.AddToBasketForm):
            def get_variant_child_extra_data(self, child, info):
                data = super().get_variant_child_extra_data(child, info)
                data["price"] = str(info.price.incl_tax)
                return data

        form = PricedForm(basket=self.basket, product=self.parent)

        children = form.variant_axes_data["children"]
        self.assertEqual({child["price"] for child in children}, {"9.99"})
        # the standard data is still there
        self.assertEqual(children[0]["child_id"], self.children[0].id)

    def test_the_data_is_json_serializable(self):
        json.dumps(self.get_form().variant_axes_data)


class TestVariantAxesLimitAndFallback(TestCase):
    def setUp(self):
        self.basket = factories.BasketFactory()
        self.parent, *_ = create_option_parent(
            {"size": ["S", "M", "L"]}, [{"size": "S"}, {"size": "M"}, {"size": "L"}]
        )

    def get_form(self):
        return forms.AddToBasketForm(basket=self.basket, product=self.parent)

    def test_parents_with_more_children_than_the_limit_get_the_single_select(self):
        with override_settings(OSCAR_VARIANT_AXES_MAX_CHILDREN=2):
            form = self.get_form()

        self.assertIsNone(form.variant_axes)
        self.assertNotIn("variant_size", form.fields)
        self.assertTrue(form.fields["child_id"].required)
        self.assertEqual(len(form.fields["child_id"].choices), 3)

    def test_the_limit_is_inclusive(self):
        with override_settings(OSCAR_VARIANT_AXES_MAX_CHILDREN=3):
            self.assertIsNotNone(self.get_form().variant_axes)

    def test_no_limit(self):
        with override_settings(OSCAR_VARIANT_AXES_MAX_CHILDREN=None):
            self.assertIsNotNone(self.get_form().variant_axes)

    def test_the_default_limit_is_200(self):
        self.assertEqual(settings.OSCAR_VARIANT_AXES_MAX_CHILDREN, 200)

    def test_the_reason_is_logged(self):
        with override_settings(OSCAR_VARIANT_AXES_MAX_CHILDREN=2):
            with self.assertLogs("oscar.basket", level="INFO") as logs:
                self.get_form()
        self.assertIn("OSCAR_VARIANT_AXES_MAX_CHILDREN", logs.output[0])
        self.assertIn(str(self.parent.pk), logs.output[0])

    def test_children_that_cannot_be_told_apart_are_logged_with_the_reason(self):
        parent, *_ = create_parent_with_children(
            ["size"], [{"size": "S"}, {"size": "S"}]
        )
        with self.assertLogs("oscar.basket", level="INFO") as logs:
            forms.AddToBasketForm(basket=self.basket, product=parent)
        self.assertIn("same combination", logs.output[0])


class TestPostedChildIdAndAxes(TestCase):
    """The axes decide which child it is: a child_id that comes with them is not trusted."""

    def setUp(self):
        self.basket = factories.BasketFactory()
        self.parent, _attributes, self.children = create_parent_with_children(
            ["colour", "size"],
            [
                {"colour": "red", "size": "S"},
                {"colour": "red", "size": "L"},
                {"colour": "blue", "size": "S"},
            ],
        )

    def get_form(self, **data):
        data.setdefault("quantity", 1)
        return forms.AddToBasketForm(basket=self.basket, product=self.parent, data=data)

    def test_the_axes_win_over_a_child_id_that_disagrees(self):
        form = self.get_form(
            child_id=self.children[0].id, variant_colour="blue", variant_size="S"
        )

        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.product, self.children[2])
        self.assertEqual(form.cleaned_data["child_id"], self.children[2].id)

    def test_a_child_id_that_is_not_a_child_is_ignored_when_the_axes_are_given(self):
        form = self.get_form(child_id=999999, variant_colour="blue", variant_size="S")

        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.product, self.children[2])

    def test_a_child_id_does_not_complete_a_partial_selection(self):
        form = self.get_form(child_id=self.children[0].id, variant_colour="blue")

        self.assertFalse(form.is_valid())
        self.assertIn("variant_size", form.errors)
        # the child_id that came with the selection was not used
        self.assertIsNone(form.cleaned_data.get("child_id"))

    def test_a_child_id_alone_still_works(self):
        form = self.get_form(child_id=self.children[1].id)

        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.product, self.children[1])

    def test_a_child_that_is_not_public_cannot_be_posted(self):
        self.children[1].is_public = False
        self.children[1].save()
        form = self.get_form(child_id=self.children[1].id)

        self.assertFalse(form.is_valid())
        self.assertEqual(form.errors["child_id"], ["Please select a valid product"])

    def test_a_child_of_another_parent_cannot_be_posted(self):
        _parent, _attributes, others = create_parent_with_children(
            ["size"], [{"size": "S"}]
        )
        form = self.get_form(child_id=others[0].id)

        self.assertFalse(form.is_valid())
        self.assertEqual(form.errors["child_id"], ["Please select a valid product"])

    def test_a_child_id_that_is_not_a_number_is_refused(self):
        form = self.get_form(child_id="abc")

        self.assertFalse(form.is_valid())
        self.assertIn("child_id", form.errors)


class TestVariantAxisFieldsOfOtherTypes(TestCase):
    def setUp(self):
        self.basket = factories.BasketFactory()

    def get_form(self, parent, data=None):
        return forms.AddToBasketForm(basket=self.basket, product=parent, data=data)

    def test_a_boolean_axis(self):
        parent, _attributes, children = create_parent_with_children(
            ["gift"], [{"gift": True}, {"gift": False}], attribute_type="boolean"
        )
        form = self.get_form(parent, {"quantity": 1, "variant_gift": "0"})

        self.assertEqual(
            list(form.fields["variant_gift"].choices),
            [("", "------"), ("0", "No"), ("1", "Yes")],
        )
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.product, children[1])

    def test_a_date_axis(self):
        parent, _attributes, children = create_parent_with_children(
            ["starts"],
            [
                {"starts": datetime.date(2026, 5, 1)},
                {"starts": datetime.date(2026, 1, 20)},
            ],
            attribute_type="date",
        )
        form = self.get_form(parent, {"quantity": 1, "variant_starts": "2026-05-01"})

        self.assertEqual(
            [key for key, _label in form.fields["variant_starts"].choices],
            ["", "2026-01-20", "2026-05-01"],
        )
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.product, children[0])


class TestVariantAxisFieldsWithAFormPrefix(TestCase):
    def setUp(self):
        self.basket = factories.BasketFactory()
        self.parent, _attributes, self.children = create_parent_with_children(
            ["colour", "size"],
            [{"colour": "red", "size": "S"}, {"colour": "blue", "size": "S"}],
        )

    def test_the_data_for_javascript_uses_the_names_in_the_html(self):
        form = forms.AddToBasketForm(
            basket=self.basket, product=self.parent, prefix="shirt"
        )

        data = form.variant_axes_data
        self.assertEqual(
            [axis["field"] for axis in data["axes"]],
            ["shirt-variant_colour", "shirt-variant_size"],
        )
        self.assertEqual(
            set(data["children"][0]["values"]),
            {"shirt-variant_colour", "shirt-variant_size"},
        )
        self.assertIn('name="shirt-variant_colour"', str(form["variant_colour"]))

    def test_a_selection_is_resolved_with_a_prefix(self):
        form = forms.AddToBasketForm(
            basket=self.basket,
            product=self.parent,
            prefix="shirt",
            data={
                "shirt-quantity": 1,
                "shirt-variant_colour": "blue",
                "shirt-variant_size": "S",
            },
        )

        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.product, self.children[1])


class TestVariantAxesDataIsSerializable(TestCase):
    def test_extra_data_can_hold_decimals_dates_and_lazy_strings(self):
        class ExtraDataForm(forms.AddToBasketForm):
            def get_variant_child_extra_data(self, child, info):
                return {
                    "price": decimal.Decimal("9.99"),
                    "since": datetime.date(2026, 1, 2),
                    "label": gettext_lazy("In stock"),
                }

        parent, _attributes, _children = create_parent_with_children(
            ["size"], [{"size": "S"}]
        )
        form = ExtraDataForm(basket=factories.BasketFactory(), product=parent)

        html = str(form["child_id"])
        data = json.loads(
            unescape(re.search(r'data-variant-axes="([^"]*)"', html).group(1))
        )

        self.assertEqual(
            {k: data["children"][0][k] for k in ("price", "since", "label")},
            {"price": "9.99", "since": "2026-01-02", "label": "In stock"},
        )

    def test_labels_with_markup_cannot_break_out_of_the_attribute(self):
        parent, _attributes, _children = create_parent_with_children(
            ["size"], [{"size": '"><script>alert(1)</script> & co'}]
        )
        form = forms.AddToBasketForm(basket=factories.BasketFactory(), product=parent)

        html = str(form["child_id"])

        self.assertNotIn(
            "<script>alert", html.split("data-variant-axes=")[1].split(">")[0]
        )
        data = json.loads(
            unescape(re.search(r'data-variant-axes="([^"]*)"', html).group(1))
        )
        self.assertEqual(
            data["axes"][0]["values"][0]["label"], '"><script>alert(1)</script> & co'
        )


class TestEntityAxisOnTheForm(TestCase):
    def setUp(self):
        self.basket = factories.BasketFactory()
        self.parent, _attribute, self.entities, self.children = create_entity_parent(
            ["Red", "Blue"], ["Red", "Blue"]
        )

    def key(self, name):
        return "catalogue.attributeoptiongroup:%d" % self.entities[name].pk

    def get_form(self, form_class=forms.AddToBasketForm, data=None):
        return form_class(basket=self.basket, product=self.parent, data=data)

    def test_the_choices_have_the_key_of_the_entity_and_its_name(self):
        form = self.get_form()

        self.assertEqual(
            list(form.fields["variant_colour"].choices),
            [("", "------"), (self.key("Blue"), "Blue"), (self.key("Red"), "Red")],
        )

    def test_a_selection_is_resolved(self):
        form = self.get_form(data={"quantity": 1, "variant_colour": self.key("Blue")})

        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.product, self.children[1])

    def test_a_form_can_add_what_it_knows_about_an_entity(self):
        class SwatchForm(forms.AddToBasketForm):
            def get_variant_axis_value_extra_data(self, axis, value):
                return {"hex": "#" + value.source.name.lower(), "key": "ignored"}

        values = self.get_form(SwatchForm).variant_axes_data["axes"][0]["values"]

        self.assertEqual(
            values,
            [
                {"hex": "#blue", "key": self.key("Blue"), "label": "Blue"},
                {"hex": "#red", "key": self.key("Red"), "label": "Red"},
            ],
        )

    def test_a_form_can_choose_the_widget_of_an_axis(self):
        class RadioForm(forms.AddToBasketForm):
            disabled_values_seen = None

            def get_variant_axis_widget(self, axis, disabled_values):
                self.disabled_values_seen = disabled_values
                return RadioSelect()

        form = self.get_form(RadioForm)

        self.assertIsInstance(form.fields["variant_colour"].widget, RadioSelect)
        self.assertIn('type="radio"', str(form["variant_colour"]))
        self.assertEqual(form.disabled_values_seen, [])

    def test_the_widget_gets_the_values_that_cannot_be_bought(self):
        self.children[0].stockrecords.update(num_in_stock=0)

        class SeeingForm(forms.AddToBasketForm):
            disabled_values_seen = None

            def get_variant_axis_widget(self, axis, disabled_values):
                self.disabled_values_seen = disabled_values
                return super().get_variant_axis_widget(axis, disabled_values)

        self.assertEqual(
            self.get_form(SeeingForm).disabled_values_seen, [self.key("Red")]
        )

    def test_by_default_a_value_has_only_a_key_and_a_label(self):
        values = self.get_form().variant_axes_data["axes"][0]["values"]

        self.assertEqual(
            [set(value) for value in values], [{"key", "label"}, {"key", "label"}]
        )
