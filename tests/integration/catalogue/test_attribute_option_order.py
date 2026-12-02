from django.test import TestCase

from oscar.apps.catalogue.models import AttributeOption
from oscar.test import factories

from .test_variant_axes import create_option_parent


class TestAttributeOptionOrder(TestCase):
    def setUp(self):
        self.group = factories.AttributeOptionGroupFactory()

    def option(self, label, display_order=None):
        values = {} if display_order is None else {"display_order": display_order}
        return factories.AttributeOptionFactory(
            group=self.group, option=label, **values
        )

    def labels(self):
        return [option.option for option in self.group.options.all()]

    def test_the_display_order_defaults_to_zero(self):
        self.assertEqual(self.option("A").display_order, 0)

    def test_options_are_listed_by_display_order(self):
        self.option("A", 3)
        self.option("B", 1)
        self.option("C", 2)

        self.assertEqual(self.labels(), ["B", "C", "A"])

    def test_options_with_the_same_display_order_are_listed_as_they_were_created(self):
        for label in ("C", "A", "B"):
            self.option(label)

        self.assertEqual(self.labels(), ["C", "A", "B"])

    def test_existing_options_keep_their_order_next_to_new_ones(self):
        # Options from before the display order all have 0
        self.option("old 1")
        self.option("old 2")
        self.option("new", 1)

        self.assertEqual(self.labels(), ["old 1", "old 2", "new"])

    def test_the_default_ordering_applies_to_all_options(self):
        self.option("A", 2)
        self.option("B", 1)

        self.assertEqual(
            [option.option for option in AttributeOption.objects.all()], ["B", "A"]
        )

    def test_get_choices_follows_the_order(self):
        option = factories.OptionFactory(type="select", option_group=self.group)
        self.option("A", 2)
        self.option("B", 1)

        self.assertEqual(
            [value for value, _label in option.get_choices() if value], ["B", "A"]
        )


class TestVariantAxisOrderFollowsTheDisplayOrder(TestCase):
    def labels(self, parent):
        return [v.label for v in parent.get_variant_axes().values_for_axis(0)]

    def test_values_are_listed_by_display_order(self):
        parent, _attributes, options, _children = create_option_parent(
            {"size": ["S", "M", "L"]}, [{"size": "S"}, {"size": "M"}, {"size": "L"}]
        )
        self.assertEqual(self.labels(parent), ["S", "M", "L"])

        for display_order, label in enumerate(("L", "S", "M")):
            option = options["size"][label]
            option.display_order = display_order
            option.save()

        self.assertEqual(self.labels(parent), ["L", "S", "M"])

    def test_options_with_the_same_display_order_follow_their_creation(self):
        parent, _attributes, _options, _children = create_option_parent(
            {"size": ["XL", "S", "M"]}, [{"size": "M"}, {"size": "XL"}, {"size": "S"}]
        )
        self.assertEqual(self.labels(parent), ["XL", "S", "M"])
