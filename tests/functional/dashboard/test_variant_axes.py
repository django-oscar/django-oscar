import datetime
import zoneinfo

from django import forms
from django.urls import reverse
from django.utils import timezone

from oscar.apps.catalogue.models import (
    AttributeOptionGroup,
    Product,
    ProductVariantAxis,
)
from oscar.apps.dashboard.catalogue.forms import ProductForm
from oscar.core.loading import get_class
from oscar.test import factories
from oscar.test.testcases import WebTestCase
from tests.integration.catalogue.test_variant_axes import (
    create_entity_parent,
    create_option_parent,
    create_parent_with_children,
)

DashboardPermission = get_class("dashboard.permissions", "DashboardPermission")


class VariantAxesDashboardTest(WebTestCase):
    is_staff = True
    permissions = DashboardPermission.get(
        "catalogue", "view_product", "change_product", "add_product"
    )

    def get_page(self, url):
        return self.app.get(url, user=self.user)

    def product_page(self, product):
        return self.get_page(
            reverse("dashboard:catalogue-product", kwargs={"pk": product.pk})
        )

    @staticmethod
    def axes_field(page):
        """The variant axes select of the product form, or None."""
        fields = page.forms["create_update_product_form"].fields
        return fields["variant_axes"][0] if "variant_axes" in fields else None

    def check(self, page, *attributes):
        """Select the given attributes as variant axes, and nothing else."""
        self.axes_field(page).value = [str(attribute.pk) for attribute in attributes]
        return page.forms["create_update_product_form"]

    def save(self, form):
        """Submit a form that is expected to be saved."""
        response = form.submit()
        self.assertEqual(response.status_code, 302)
        return response


class TestVariantAxesField(VariantAxesDashboardTest):
    def setUp(self):
        super().setUp()
        self.parent, self.attributes, self.children = create_parent_with_children(
            ["colour", "size"],
            [
                {"colour": "red", "size": "S"},
                {"colour": "blue", "size": "S"},
            ],
        )
        # create_parent_with_children already made both attributes axes
        self.parent.variant_axis_links.all().delete()

    def axis_codes(self):
        return [axis.code for axis in self.parent.get_variant_axis_attributes()]

    def test_parent_page_offers_the_attributes_of_its_product_class(self):
        page = self.product_page(self.parent)

        self.assertEqual(
            sorted(value for value, _selected, _label in self.axes_field(page).options),
            sorted(str(attribute.pk) for attribute in self.attributes.values()),
        )
        self.assertContains(page, "Variant axes")

    def test_selected_attributes_become_the_variant_axes(self):
        page = self.product_page(self.parent)
        self.save(self.check(page, self.attributes["size"]))

        self.assertEqual(self.axis_codes(), ["size"])

    def test_axes_are_shown_as_selected(self):
        self.save(self.check(self.product_page(self.parent), self.attributes["size"]))
        page = self.product_page(self.parent)

        self.assertEqual(self.axes_field(page).value, [str(self.attributes["size"].pk)])

    def test_unselected_attributes_are_removed(self):
        self.save(
            self.check(
                self.product_page(self.parent),
                self.attributes["colour"],
                self.attributes["size"],
            )
        )
        self.assertEqual(sorted(self.axis_codes()), ["colour", "size"])

        self.save(self.check(self.product_page(self.parent), self.attributes["colour"]))

        self.assertEqual(self.axis_codes(), ["colour"])

    def test_new_axes_come_after_the_existing_ones(self):
        self.save(self.check(self.product_page(self.parent), self.attributes["size"]))
        self.save(
            self.check(
                self.product_page(self.parent),
                self.attributes["colour"],
                self.attributes["size"],
            )
        )

        # colour sorts before size by code, but size was there first
        self.assertEqual(self.axis_codes(), ["size", "colour"])

    def test_no_axes_without_attributes_that_can_tell_children_apart(self):
        product_class = factories.ProductClassFactory(name="Plain")
        product_class.attributes.create(name="Story", code="story", type="richtext")
        parent = factories.ProductFactory(
            structure=Product.PARENT, product_class=product_class
        )

        self.assertIsNone(self.axes_field(self.product_page(parent)))

    def test_not_offered_for_standalone_and_child_products(self):
        standalone = factories.ProductFactory()
        standalone.product_class.attributes.create(name="Size", code="size")
        self.assertIsNone(self.axes_field(self.product_page(standalone)))

        child_page = self.get_page(
            reverse("dashboard:catalogue-product", kwargs={"pk": self.children[0].pk})
        )
        self.assertIsNone(self.axes_field(child_page))


class TestVariantAxesInTheVariantsTab(VariantAxesDashboardTest):
    def setUp(self):
        super().setUp()
        self.parent, self.attributes, self.children = create_parent_with_children(
            ["colour", "size"],
            [
                {"colour": "red", "size": "S"},
                {"colour": "blue", "size": "S"},
            ],
        )

    def tab(self, page, tab_id):
        return page.html.find(id=tab_id)

    def test_field_is_in_the_variants_tab_and_not_in_the_details_tab(self):
        page = self.product_page(self.parent)

        self.assertIsNotNone(
            self.tab(page, "child_products").find("select", {"name": "variant_axes"})
        )
        self.assertIsNone(
            self.tab(page, "product_details").find("select", {"name": "variant_axes"})
        )

    def test_table_has_a_column_with_the_axis_values_of_each_child(self):
        page = self.product_page(self.parent)
        table = self.tab(page, "child_products").find("table")

        headers = [th.get_text(strip=True) for th in table.find_all("th")]
        self.assertIn("Variant axes: Colour / Size", headers)
        rows = [
            [td.get_text(strip=True) for td in row.find_all("td")]
            for row in table.find_all("tr")
            if row.find("td")
        ]
        self.assertEqual(sorted(row[2] for row in rows), ["blue / S", "red / S"])

    def test_children_that_are_not_public_are_listed_too(self):
        self.children[1].is_public = False
        self.children[1].save()
        page = self.product_page(self.parent)

        self.assertContains(page, "blue / S")

    def test_problem_rows_are_highlighted(self):
        self.children[1].attr.colour = "red"
        self.children[1].attr.save()  # same combination as the other child
        page = self.product_page(self.parent)

        rows = self.tab(page, "child_products").find_all("tr", class_="table-warning")
        self.assertEqual(len(rows), 2)

    def test_child_without_a_value_shows_a_dash_and_is_highlighted(self):
        self.children[1].attribute_values.filter(
            attribute=self.attributes["size"]
        ).delete()
        page = self.product_page(self.parent)

        rows = self.tab(page, "child_products").find_all("tr", class_="table-warning")
        self.assertEqual(len(rows), 1)
        self.assertIn("blue", rows[0].get_text())
        self.assertIn("\u2014", rows[0].get_text())

    def test_no_axes_column_for_a_parent_without_axes(self):
        self.parent.variant_axis_links.all().delete()
        page = self.product_page(self.parent)

        self.assertNotIn("variant_axes", page.context)
        table = self.tab(page, "child_products").find("table")
        self.assertFalse(
            [th for th in table.find_all("th") if "Variant axes" in th.get_text()]
        )
        # the field to set them is still there
        self.assertIsNotNone(self.axes_field(page))


class TestVariantAxesWarning(VariantAxesDashboardTest):
    def setUp(self):
        super().setUp()
        self.parent, self.attributes, self.children = create_parent_with_children(
            ["size"], [{"size": "S"}, {"size": "M"}]
        )

    def test_no_warning_when_every_child_has_its_own_value(self):
        page = self.product_page(self.parent)
        response = page.forms["create_update_product_form"].submit().follow()

        self.assertNotContains(response, "cannot be told apart")

    def test_warning_when_a_child_has_the_same_values_as_another(self):
        # the dashboard refuses this for a child, but imports and the admin do not
        self.children[1].attr.size = "S"
        self.children[1].attr.save()

        response = (
            self.product_page(self.parent)
            .forms["create_update_product_form"]
            .submit()
            .follow()
        )

        self.assertContains(response, "cannot be told apart")
        self.assertContains(response, "same combination")

    def test_warning_when_a_child_has_no_value(self):
        self.children[1].attribute_values.all().delete()

        response = (
            self.product_page(self.parent)
            .forms["create_update_product_form"]
            .submit()
            .follow()
        )

        self.assertContains(response, "cannot be told apart")
        self.assertContains(response, "no value for")


class TestVariantAxesAlert(VariantAxesDashboardTest):
    def alert(self, page):
        return page.html.find(id="child_products").find(class_="variant-axes-problems")

    def test_problems_are_shown_when_the_page_loads(self):
        parent, _attributes, _children = create_parent_with_children(
            ["size"], [{"size": "S"}, {"size": "S"}, {}]
        )
        alert = self.alert(self.product_page(parent))

        self.assertIsNotNone(alert)
        text = alert.get_text(" ", strip=True)
        self.assertIn("cannot be told apart yet", text)
        self.assertIn("same combination", text)
        self.assertIn("no value for", text)
        self.assertEqual(len(alert.find_all("li")), 2)

    def test_no_alert_when_the_variants_can_be_told_apart(self):
        parent, _attributes, _children = create_parent_with_children(
            ["size"], [{"size": "S"}, {"size": "M"}]
        )
        self.assertIsNone(self.alert(self.product_page(parent)))

    def test_not_public_variants_count(self):
        parent, _attributes, children = create_parent_with_children(
            ["size"], [{"size": "S"}, {"size": "S"}]
        )
        children[1].is_public = False
        children[1].save()

        self.assertIsNotNone(self.alert(self.product_page(parent)))


class TestVariantAxesOnTheChildForm(VariantAxesDashboardTest):
    def setUp(self):
        super().setUp()
        self.parent, self.attributes, self.children = create_parent_with_children(
            ["colour", "size"],
            [
                {"colour": "red", "size": "S"},
                {"colour": "blue", "size": "S"},
            ],
        )

    def child_form(self, child):
        page = self.get_page(
            reverse("dashboard:catalogue-product", kwargs={"pk": child.pk})
        )
        return page.forms["create_update_product_form"]

    def new_child_form(self, parent=None):
        url = reverse(
            "dashboard:catalogue-product-create-child",
            kwargs={"parent_pk": (parent or self.parent).pk},
        )
        return self.get_page(url).forms["create_update_product_form"]

    def test_the_axis_fields_say_what_they_are_for(self):
        page = self.get_page(
            reverse("dashboard:catalogue-product", kwargs={"pk": self.children[0].pk})
        )

        self.assertContains(page, "Tells this variant apart from the other variants of")

    def test_a_value_is_required_for_every_axis(self):
        form = self.child_form(self.children[0])
        form["attr_size"] = ""

        response = form.submit()

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "This field is required")
        self.assertEqual(list(response.context["form"].errors), ["attr_size"])

    def test_saving_a_variant_that_changed_nothing_is_not_a_duplicate_of_itself(self):
        response = self.child_form(self.children[0]).submit()

        self.assertEqual(response.status_code, 302)

    def test_values_of_another_variant_are_refused(self):
        form = self.child_form(self.children[1])
        form["attr_colour"] = "red"

        response = form.submit()

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Another variant of")
        self.assertContains(response, "already has these values: Colour: red, Size: S")
        self.assertEqual(
            Product.objects.get(pk=self.children[1].pk).attr.colour, "blue"
        )

    def test_a_value_is_compared_without_its_spelling_around_it(self):
        form = self.child_form(self.children[1])
        form["attr_colour"] = "  red "

        self.assertContains(form.submit(), "already has these values")

    def test_a_new_combination_is_saved(self):
        form = self.child_form(self.children[1])
        form["attr_colour"] = "green"

        self.assertEqual(form.submit().status_code, 302)

        self.assertEqual(
            Product.objects.get(pk=self.children[1].pk).attr.colour, "green"
        )

    def test_a_new_variant_needs_values_and_cannot_repeat_a_combination(self):
        form = self.new_child_form()
        form["title"] = "Nice"
        response = form.submit()
        self.assertContains(response, "This field is required")

        form = self.new_child_form()
        form["title"] = "Nice"
        form["attr_colour"] = "red"
        form["attr_size"] = "S"
        self.assertContains(form.submit(), "already has these values")
        self.assertEqual(self.parent.children.count(), 2)

        form = self.new_child_form()
        form["title"] = "Nice"
        form["attr_colour"] = "red"
        form["attr_size"] = "L"
        self.assertEqual(form.submit().status_code, 302)
        self.assertEqual(self.parent.children.count(), 3)

    def test_variants_that_are_not_public_count_as_well(self):
        self.children[0].is_public = False
        self.children[0].save()
        form = self.child_form(self.children[1])
        form["attr_colour"] = "red"

        response = form.submit()

        self.assertContains(response, "which is not public, already has these values")

    def test_option_attributes_are_compared_by_option(self):
        _parent, _attributes, options, children = create_option_parent(
            {"size": ["Small", "Large"]}, [{"size": "Small"}, {"size": "Large"}]
        )
        page = self.get_page(
            reverse("dashboard:catalogue-product", kwargs={"pk": children[1].pk})
        )
        form = page.forms["create_update_product_form"]
        form["attr_size"] = str(options["size"]["Small"].pk)

        self.assertContains(form.submit(), "already has these values: Size: Small")

    def test_a_parent_without_axes_changes_nothing_for_its_children(self):
        self.parent.variant_axis_links.all().delete()
        form = self.child_form(self.children[1])
        form["attr_colour"] = "red"
        form["attr_size"] = "S"

        self.assertEqual(form.submit().status_code, 302)


class TestVariantAxesForm(VariantAxesDashboardTest):
    def test_save_sets_positions(self):
        parent, attributes, _children = create_parent_with_children(
            ["colour", "size"], []
        )
        parent.variant_axis_links.all().delete()

        form = ProductForm(
            parent.product_class,
            instance=parent,
            data={
                "title": parent.title,
                "structure": "parent",
                "is_public": "on",
                "variant_axes": [attributes["colour"].pk, attributes["size"].pk],
            },
        )
        self.assertTrue(form.is_valid(), form.errors)
        form.save()

        self.assertEqual(
            list(parent.variant_axis_links.values_list("attribute__code", "position")),
            [("colour", 0), ("size", 1)],
        )

    def test_axes_are_kept_when_the_form_was_posted_without_the_field(self):
        parent, _attributes, _children = create_parent_with_children(
            ["colour", "size"], []
        )

        form = ProductForm(
            parent.product_class,
            instance=parent,
            data={"title": parent.title, "structure": "parent", "is_public": "on"},
        )
        self.assertTrue(form.is_valid(), form.errors)
        form.save()

        self.assertEqual(
            [axis.code for axis in parent.get_variant_axis_attributes()],
            ["colour", "size"],
        )

    def test_a_form_that_includes_every_field_keeps_the_positions_of_the_axes(self):
        parent, attributes, _children = create_parent_with_children(
            ["colour", "size"], []
        )
        parent.variant_axis_links.all().delete()
        ProductVariantAxis.objects.create(
            product=parent, attribute=attributes["size"], position=0
        )

        class AllFieldsProductForm(ProductForm):
            class Meta(ProductForm.Meta):
                fields = None
                exclude = [  # pylint: disable=modelform-uses-exclude
                    "categories",
                    "attributes",
                    "recommended_products",
                    "product_options",
                    "product_class",
                ]

        form = AllFieldsProductForm(
            parent.product_class,
            instance=parent,
            data={
                "title": parent.title,
                "structure": "parent",
                "is_public": "on",
                "priority": "0",
                "variant_axes": [attributes["colour"].pk, attributes["size"].pk],
            },
        )
        self.assertTrue(form.is_valid(), form.errors)
        form.save()

        self.assertEqual(
            list(parent.variant_axis_links.values_list("attribute__code", "position")),
            [("size", 0), ("colour", 1)],
        )

    def test_all_axes_are_removed_when_the_field_was_posted_empty(self):
        parent, _attributes, _children = create_parent_with_children(
            ["colour", "size"], []
        )
        page = self.product_page(parent)
        self.save(self.check(page))

        self.assertEqual(parent.get_variant_axis_attributes(), [])


class TestVariantAxesOfOtherTypesInTheDashboard(VariantAxesDashboardTest):
    def child_form(self, child):
        page = self.get_page(
            reverse("dashboard:catalogue-product", kwargs={"pk": child.pk})
        )
        return page.forms["create_update_product_form"]

    def test_a_boolean_axis_can_be_saved_as_no(self):
        _parent, _attributes, children = create_parent_with_children(
            ["gift"], [{"gift": True}, {"gift": False}], attribute_type="boolean"
        )
        form = self.child_form(children[1])
        self.assertFalse(form["attr_gift"].checked)

        self.save(form)

        self.assertIs(Product.objects.get(pk=children[1].pk).attr.gift, False)

    def test_a_boolean_axis_is_never_required(self):
        _parent, _attributes, children = create_parent_with_children(
            ["gift"], [{"gift": True}], attribute_type="boolean"
        )
        form = self.child_form(children[0])
        form["attr_gift"].checked = False

        self.save(form)

        self.assertIs(Product.objects.get(pk=children[0].pk).attr.gift, False)

    def test_the_values_of_a_boolean_axis_cannot_repeat(self):
        _parent, _attributes, children = create_parent_with_children(
            ["gift"], [{"gift": True}, {"gift": False}], attribute_type="boolean"
        )
        form = self.child_form(children[1])
        form["attr_gift"].checked = True

        response = form.submit()

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "already has these values: Gift: Yes")

    def test_a_datetime_is_the_same_moment_in_every_time_zone(self):
        starts = datetime.datetime(2030, 1, 1, 12, 0, tzinfo=datetime.timezone.utc)
        parent, _attributes, children = create_parent_with_children(
            ["starts"],
            [{"starts": starts}, {"starts": starts + datetime.timedelta(hours=3)}],
            attribute_type="datetime",
        )

        # 13:00 in Amsterdam is 12:00 UTC, the time of the first variant
        with timezone.override(zoneinfo.ZoneInfo("Europe/Amsterdam")):
            form = ProductForm(
                parent.product_class,
                instance=children[1],
                parent=parent,
                data={"structure": "child", "attr_starts": "2030-01-01 13:00"},
            )
            self.assertFalse(form.is_valid())
            self.assertIn("already has these values", " ".join(form.non_field_errors()))

            form = ProductForm(
                parent.product_class,
                instance=children[1],
                parent=parent,
                data={"structure": "child", "attr_starts": "2030-01-01 18:30"},
            )
            self.assertTrue(form.is_valid(), form.errors)


class TestVariantsThatHaveNoValueYet(VariantAxesDashboardTest):
    def setUp(self):
        super().setUp()
        self.parent, self.attributes, self.children = create_parent_with_children(
            ["colour", "size"],
            [{"colour": "red", "size": "S"}, {"colour": "blue", "size": "S"}],
        )
        # The axis size was added to the parent after this variant was made
        self.children[1].attribute_values.filter(
            attribute=self.attributes["size"]
        ).delete()

    def child_page(self):
        return self.get_page(
            reverse("dashboard:catalogue-product", kwargs={"pk": self.children[1].pk})
        )

    def test_it_can_still_be_saved_for_other_changes(self):
        page = self.child_page()

        self.save(page.forms["create_update_product_form"])

    def test_the_page_says_what_is_missing(self):
        self.assertContains(self.child_page(), "It has no value yet")

    def test_a_value_it_has_cannot_be_emptied(self):
        form = self.child_page().forms["create_update_product_form"]
        form["attr_colour"] = ""

        response = form.submit()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(list(response.context["form"].errors), ["attr_colour"])

    def test_it_can_be_given_the_value(self):
        form = self.child_page().forms["create_update_product_form"]
        form["attr_size"] = "L"

        self.save(form)

        self.assertEqual(Product.objects.get(pk=self.children[1].pk).attr.size, "L")

    def test_it_is_still_refused_the_values_of_another_variant(self):
        form = self.child_page().forms["create_update_product_form"]
        form["attr_colour"] = "red"
        form["attr_size"] = "S"

        self.assertContains(form.submit(), "already has these values")


class TestVariantAxesAlertWording(VariantAxesDashboardTest):
    def alert(self, page):
        return page.html.find(id="child_products").find(class_="variant-axes-problems")

    def test_it_says_when_the_product_page_is_affected(self):
        parent, _attributes, _children = create_parent_with_children(
            ["size"], [{"size": "S"}, {"size": "S"}]
        )

        text = self.alert(self.product_page(parent)).get_text(" ", strip=True)

        self.assertIn("customers see a single selection", text)

    def test_it_says_when_only_variants_that_are_not_public_are_the_problem(self):
        parent, _attributes, children = create_parent_with_children(
            ["size"], [{"size": "S"}, {"size": "S"}]
        )
        children[1].is_public = False
        children[1].save()

        text = self.alert(self.product_page(parent)).get_text(" ", strip=True)

        self.assertIn("only in variants that are not public", text)
        self.assertNotIn("customers see a single selection", text)


class TestAnAxisWhoseAttributeIsNoLongerAllowed(VariantAxesDashboardTest):
    def test_it_is_not_offered_and_saving_the_parent_removes_it(self):
        parent, attributes, _children = create_parent_with_children(
            ["colour", "size"], [{"colour": "red", "size": "S"}]
        )
        attributes["size"].type = "richtext"
        attributes["size"].save()

        page = self.product_page(parent)
        offered = [value for value, _selected, _label in self.axes_field(page).options]
        self.assertEqual(offered, [str(attributes["colour"].pk)])

        self.save(self.check(page, attributes["colour"]))

        self.assertEqual(
            [axis.code for axis in parent.get_variant_axis_attributes()], ["colour"]
        )


class TestEntityAxisInTheDashboard(VariantAxesDashboardTest):
    """Oscar has no form field for entities: a project sets one, the axes use it."""

    @staticmethod
    def form_class(with_a_field):
        factories_ = dict(ProductForm.FIELD_FACTORIES)
        if with_a_field:
            factories_["entity"] = lambda attribute: forms.ModelChoiceField(
                queryset=AttributeOptionGroup.objects.all(),
                label=attribute.name,
                required=attribute.required,
            )

        class EntityProductForm(ProductForm):
            FIELD_FACTORIES = factories_

        return EntityProductForm

    def setUp(self):
        super().setUp()
        self.parent, self.attribute, self.entities, self.children = (
            create_entity_parent(["Red", "Blue"], ["Red", "Blue"])
        )

    def parent_form(self, form_class):
        return form_class(self.parent.product_class, instance=self.parent)

    def test_an_entity_is_not_offered_when_the_form_has_no_field_for_it(self):
        form = self.parent_form(self.form_class(with_a_field=False))

        self.assertNotIn("attr_colour", form.fields)
        self.assertNotIn("variant_axes", form.fields)

    def test_an_entity_is_offered_when_the_form_has_a_field_for_it(self):
        form = self.parent_form(self.form_class(with_a_field=True))

        self.assertIn("attr_colour", form.fields)
        self.assertEqual(
            [axis.pk for axis in form.fields["variant_axes"].queryset],
            [self.attribute.pk],
        )
        self.assertEqual(form.initial["variant_axes"], [self.attribute.pk])

    def child_form(self, child, entity):
        return self.form_class(with_a_field=True)(
            self.parent.product_class,
            instance=child,
            parent=self.parent,
            data={"structure": "child", "attr_colour": str(entity.pk)},
        )

    def test_a_child_is_refused_the_entity_of_another_child(self):
        form = self.child_form(self.children[1], self.entities["Red"])

        self.assertFalse(form.is_valid())
        self.assertIn(
            "already has these values: Colour: Red", " ".join(form.non_field_errors())
        )

    def test_a_child_can_have_an_entity_no_other_child_has(self):
        green = factories.AttributeOptionGroupFactory(name="Green")

        form = self.child_form(self.children[1], green)

        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        child = Product.objects.get(pk=self.children[1].pk)
        self.assertEqual(child.attr.colour, green)
