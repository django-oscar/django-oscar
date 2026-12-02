from django.urls import reverse

from oscar.apps.catalogue.models import AttributeOption, AttributeOptionGroup
from oscar.core.loading import get_class
from oscar.test.factories import AttributeOptionFactory, AttributeOptionGroupFactory
from oscar.test.testcases import WebTestCase

DashboardPermission = get_class("dashboard.permissions", "DashboardPermission")


class AttributeOptionOrderTest(WebTestCase):
    is_staff = True
    permissions = DashboardPermission.get(
        "catalogue",
        "view_attributeoptiongroup",
        "add_attributeoptiongroup",
        "change_attributeoptiongroup",
    )

    def setUp(self):
        super().setUp()
        self.group = AttributeOptionGroupFactory()

    def page(self, group=None):
        if group is None:
            url = reverse("dashboard:catalogue-attribute-option-group-create")
        else:
            url = reverse(
                "dashboard:catalogue-attribute-option-group-update",
                kwargs={"pk": group.pk},
            )
        return self.app.get(url, user=self.user)

    def form(self, group=None):
        return self.page(group).forms["create_update_attribute_option_group_form"]

    def labels(self, group=None):
        return [o.option for o in (group or self.group).options.all()]

    def orders(self, group=None):
        return list(
            (group or self.group).options.values_list("display_order", flat=True)
        )


class TestAttributeOptionOrderInTheDashboard(AttributeOptionOrderTest):
    def test_the_page_has_a_display_order_for_every_option(self):
        AttributeOptionFactory(group=self.group, option="A", display_order=4)
        page = self.page(self.group)

        self.assertContains(page, "Display order")
        form = page.forms["create_update_attribute_option_group_form"]
        self.assertEqual(form["options-0-display_order"].value, "4")
        # and for the extra forms for new options
        self.assertEqual(form["options-1-display_order"].value, "")

    def test_new_options_are_put_last_in_the_order_they_are_listed(self):
        form = self.form()
        form["name"] = "Sizes"
        for index, label in enumerate(("Small", "Medium", "Large")):
            form["options-%d-option" % index] = label
        form.submit()

        group = AttributeOptionGroup.objects.get(name="Sizes")
        self.assertEqual(self.labels(group), ["Small", "Medium", "Large"])
        self.assertEqual(self.orders(group), [1, 2, 3])

    def test_new_options_come_after_the_existing_ones(self):
        AttributeOptionFactory(group=self.group, option="A", display_order=5)
        AttributeOptionFactory(group=self.group, option="B", display_order=7)
        form = self.form(self.group)
        form["options-2-option"] = "C"
        form["options-3-option"] = "D"
        form.submit()

        self.assertEqual(self.labels(), ["A", "B", "C", "D"])
        self.assertEqual(self.orders(), [5, 7, 8, 9])

    def test_new_options_come_after_options_from_before_the_display_order(self):
        AttributeOptionFactory(group=self.group, option="old 1")
        AttributeOptionFactory(group=self.group, option="old 2")
        form = self.form(self.group)
        form["options-2-option"] = "new"
        form.submit()

        self.assertEqual(self.labels(), ["old 1", "old 2", "new"])
        self.assertEqual(self.orders(), [0, 0, 1])

    def test_a_given_display_order_is_saved(self):
        form = self.form()
        form["name"] = "Sizes"
        form["options-0-option"] = "Large"
        form["options-0-display_order"] = "2"
        form["options-1-option"] = "Small"
        form["options-1-display_order"] = "1"
        form.submit()

        group = AttributeOptionGroup.objects.get(name="Sizes")
        self.assertEqual(self.labels(group), ["Small", "Large"])

    def test_the_display_order_of_an_option_can_be_changed(self):
        AttributeOptionFactory(group=self.group, option="A", display_order=1)
        AttributeOptionFactory(group=self.group, option="B", display_order=2)
        form = self.form(self.group)
        form["options-0-display_order"] = "9"
        form.submit()

        self.assertEqual(self.labels(), ["B", "A"])

    def test_zero_is_a_display_order(self):
        AttributeOptionFactory(group=self.group, option="A", display_order=3)
        AttributeOptionFactory(group=self.group, option="B", display_order=4)
        form = self.form(self.group)
        form["options-1-display_order"] = "0"
        form.submit()

        self.assertEqual(self.labels(), ["B", "A"])
        self.assertEqual(self.orders(), [0, 3])

    def test_emptying_the_display_order_of_an_existing_option_keeps_it(self):
        option = AttributeOptionFactory(group=self.group, option="A", display_order=6)
        form = self.form(self.group)
        form["options-0-display_order"] = ""
        form.submit()

        option.refresh_from_db()
        self.assertEqual(option.display_order, 6)

    def test_a_negative_display_order_is_refused(self):
        AttributeOptionFactory(group=self.group, option="A", display_order=1)
        form = self.form(self.group)
        form["options-0-display_order"] = "-1"

        response = form.submit()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(AttributeOption.objects.get().display_order, 1)
