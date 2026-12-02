import datetime
import zoneinfo
from unittest import mock

from django.core.exceptions import ValidationError
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from oscar.apps.catalogue.models import Product, ProductAttribute, ProductVariantAxis
from oscar.apps.catalogue.variant_axes import (
    VariantAxes,
    VariantAxisValue,
    natural_sort_key,
)
from oscar.test import factories


def create_parent_with_children(axes, children, attribute_type="text", **kwargs):
    """
    Create a parent with an attribute of ``attribute_type`` (text by default)
    for every axis name in ``axes``, and a child for every dict in ``children``
    that maps an axis name to a value.
    """
    product_class = factories.ProductClassFactory()
    attributes = {
        name: product_class.attributes.create(
            name=name.title(), code=name, type=attribute_type
        )
        for name in axes
    }
    parent = factories.ProductFactory(
        structure=Product.PARENT, product_class=product_class, stockrecords=[], **kwargs
    )
    for position, name in enumerate(axes):
        ProductVariantAxis.objects.create(
            product=parent, attribute=attributes[name], position=position
        )
    created = []
    for values in children:
        child = factories.ProductFactory(
            structure=Product.CHILD, parent=parent, product_class=None, categories=[]
        )
        for name, value in values.items():
            setattr(child.attr, name, value)
        child.attr.save()
        created.append(child)
    return parent, attributes, created


class TestVariantAxes(TestCase):
    def test_product_without_axes_has_no_variant_axes(self):
        parent = factories.ProductFactory(structure=Product.PARENT)
        self.assertEqual(parent.get_variant_axis_attributes(), [])
        self.assertIsNone(parent.get_variant_axes())

        standalone = factories.ProductFactory()
        self.assertEqual(standalone.get_variant_axis_attributes(), [])
        self.assertIsNone(standalone.get_variant_axes())

    def test_axes_are_ordered_by_position(self):
        parent, attributes, _ = create_parent_with_children(["colour", "size"], [])
        ProductVariantAxis.objects.filter(
            product=parent, attribute=attributes["colour"]
        ).update(position=5)

        self.assertEqual(
            [axis.code for axis in parent.get_variant_axis_attributes()],
            ["size", "colour"],
        )

    def test_the_variant_axes_hold_the_value_of_every_child_per_axis(self):
        parent, _, children = create_parent_with_children(
            ["colour", "size"],
            [
                {"colour": "red", "size": "S"},
                {"colour": "red", "size": "L"},
                {"colour": "blue", "size": "S"},
            ],
        )
        axes = parent.get_variant_axes()

        self.assertEqual([axis.code for axis in axes.attributes], ["colour", "size"])
        self.assertEqual(
            [tuple(value.label for value in values) for _child, values in axes.rows],
            [("red", "S"), ("red", "L"), ("blue", "S")],
        )
        self.assertEqual(axes.errors, [])
        self.assertTrue(axes.is_valid)
        self.assertEqual([v.label for v in axes.values_for_axis(0)], ["blue", "red"])
        self.assertEqual([v.label for v in axes.values_for_axis(1)], ["L", "S"])
        self.assertEqual(axes.child_for(("blue", "S")), children[2])
        self.assertIsNone(axes.child_for(("blue", "L")))

    def test_non_public_children_are_left_out(self):
        parent, _, children = create_parent_with_children(
            ["size"], [{"size": "S"}, {"size": "L"}]
        )
        children[1].is_public = False
        children[1].save()

        axes = parent.get_variant_axes()
        self.assertEqual([v.label for v in axes.values_for_axis(0)], ["S"])

    def test_value_inherited_from_the_parent_does_not_count(self):
        parent, _, _children = create_parent_with_children(
            ["size"], [{"size": "S"}, {}]
        )
        parent.attr.size = "XL"
        parent.attr.save()

        axes = parent.get_variant_axes()
        self.assertEqual(
            [tuple(v and v.label for v in values) for _child, values in axes.rows],
            [("S",), (None,)],
        )
        self.assertFalse(axes.is_valid)

    def test_child_missing_a_value_is_an_error(self):
        parent, _, _children = create_parent_with_children(
            ["colour", "size"], [{"colour": "red", "size": "S"}, {"colour": "blue"}]
        )
        axes = parent.get_variant_axes()

        self.assertFalse(axes.is_valid)
        self.assertEqual(len(axes.errors), 1)
        self.assertIn("Size", axes.errors[0])

    def test_children_with_the_same_combination_are_an_error(self):
        parent, _, _children = create_parent_with_children(
            ["size"], [{"size": "S"}, {"size": "S"}]
        )
        axes = parent.get_variant_axes()

        self.assertFalse(axes.is_valid)
        self.assertEqual(len(axes.errors), 1)

    def test_parent_without_children_is_not_valid(self):
        parent, _, _children = create_parent_with_children(["size"], [])
        self.assertFalse(parent.get_variant_axes().is_valid)

    def test_only_a_parent_can_have_axes(self):
        product_class = factories.ProductClassFactory()
        attribute = product_class.attributes.create(name="Size", code="size")
        standalone = factories.ProductFactory(product_class=product_class)

        with self.assertRaises(ValidationError):
            ProductVariantAxis(product=standalone, attribute=attribute).clean()

    def test_axis_attribute_must_belong_to_the_product_class(self):
        parent, _, _children = create_parent_with_children(["size"], [])
        other = factories.ProductClassFactory(name="Other").attributes.create(
            name="Colour", code="colour"
        )

        with self.assertRaises(ValidationError):
            ProductVariantAxis(product=parent, attribute=other).clean()


def create_option_parent(axes, children, **kwargs):
    """
    Create a parent with an option attribute for every axis. ``axes`` maps an
    axis name to the labels of its options, in the order they are created in
    (the order of the option group), and ``children`` is a list of dicts that
    map an axis name to an option label.
    """
    product_class = factories.ProductClassFactory()
    attributes, options = {}, {}
    for name, labels in axes.items():
        group = factories.AttributeOptionGroupFactory(name=name.title())
        options[name] = {
            label: factories.AttributeOptionFactory(group=group, option=label)
            for label in labels
        }
        attributes[name] = product_class.attributes.create(
            name=name.title(),
            code=name,
            type="option",
            option_group=group,
        )
    parent = factories.ProductFactory(
        structure=Product.PARENT, product_class=product_class, stockrecords=[], **kwargs
    )
    for position, name in enumerate(axes):
        ProductVariantAxis.objects.create(
            product=parent, attribute=attributes[name], position=position
        )
    created = []
    for values in children:
        child = factories.ProductFactory(
            structure=Product.CHILD, parent=parent, product_class=None, categories=[]
        )
        for name, label in values.items():
            setattr(child.attr, name, options[name][label])
        child.attr.save()
        created.append(child)
    return parent, attributes, options, created


class TestVariantValueKeys(TestCase):
    """The key of a value identifies it and survives a rename or translation."""

    def test_option_key_is_the_option_and_survives_a_rename(self):
        parent, _attributes, options, children = create_option_parent(
            {"size": ["Small", "Large"]}, [{"size": "Small"}, {"size": "Large"}]
        )
        before = parent.get_variant_axes()
        key = before.rows[0][1][0].key

        options["size"]["Small"].option = "Petite"
        options["size"]["Small"].save()
        after = parent.get_variant_axes()

        self.assertEqual(key, str(options["size"]["Small"].pk))
        self.assertEqual(after.rows[0][1][0].key, key)
        self.assertEqual(after.rows[0][1][0].label, "Petite")
        self.assertEqual(after.child_for((key,)), children[0])

    def test_keys_of_the_other_attribute_types(self):
        product_class = factories.ProductClassFactory()

        def attribute(attribute_type):
            return product_class.attributes.create(
                name=attribute_type, code=attribute_type, type=attribute_type
            )

        self.assertEqual(attribute("text").get_variant_axis_key("  Red "), "Red")
        self.assertEqual(attribute("integer").get_variant_axis_key(42), "42")
        self.assertEqual(attribute("float").get_variant_axis_key(1.5), "1.5")
        boolean = attribute("boolean")
        self.assertEqual(boolean.get_variant_axis_key(True), "1")
        self.assertEqual(boolean.get_variant_axis_key(False), "0")
        self.assertEqual(
            attribute("date").get_variant_axis_key(datetime.date(2026, 3, 1)),
            "2026-03-01",
        )

    def test_empty_values_have_no_key(self):
        product_class = factories.ProductClassFactory()
        text = product_class.attributes.create(name="Text", code="text", type="text")
        number = product_class.attributes.create(name="N", code="n", type="integer")
        flag = product_class.attributes.create(name="F", code="f", type="boolean")

        self.assertIsNone(text.get_variant_axis_key(None))
        self.assertIsNone(text.get_variant_axis_key(""))
        self.assertIsNone(text.get_variant_axis_key("   "))
        self.assertIsNone(number.get_variant_axis_key(None))
        # zero and False are values
        self.assertEqual(number.get_variant_axis_key(0), "0")
        self.assertEqual(flag.get_variant_axis_key(False), "0")

    def test_a_child_without_a_value_has_none(self):
        parent, _attributes, _options, _children = create_option_parent(
            {"size": ["Small"]}, [{}]
        )
        self.assertEqual(parent.get_variant_axes().rows[0][1], (None,))


class TestVariantValueOrder(TestCase):
    def labels(self, parent, index=0):
        return [
            value.label for value in parent.get_variant_axes().values_for_axis(index)
        ]

    def test_options_follow_the_order_of_their_group_not_of_the_children(self):
        parent, *_ = create_option_parent(
            {"size": ["S", "M", "L", "XL"]},
            # children created in a different order
            [{"size": "XL"}, {"size": "S"}, {"size": "L"}, {"size": "M"}],
        )
        self.assertEqual(self.labels(parent), ["S", "M", "L", "XL"])

    def test_text_is_sorted_naturally(self):
        parent, *_ = create_parent_with_children(
            ["size"], [{"size": v} for v in ("S10", "S2", "s1", "S20")]
        )
        self.assertEqual(self.labels(parent), ["s1", "S2", "S10", "S20"])

    def test_numbers_are_sorted_by_size(self):
        product_class = factories.ProductClassFactory()
        attribute = product_class.attributes.create(
            name="Litres", code="litres", type="integer"
        )
        parent = factories.ProductFactory(
            structure=Product.PARENT, product_class=product_class, stockrecords=[]
        )
        ProductVariantAxis.objects.create(product=parent, attribute=attribute)
        for litres in (10, 2, 100, 5):
            child = factories.ProductFactory(
                structure=Product.CHILD,
                parent=parent,
                product_class=None,
                categories=[],
            )
            child.attr.litres = litres
            child.attr.save()

        self.assertEqual(self.labels(parent), ["2", "5", "10", "100"])

    def test_dates_are_sorted_in_time(self):
        product_class = factories.ProductClassFactory()
        attribute = product_class.attributes.create(
            name="Starts", code="starts", type="date"
        )
        parent = factories.ProductFactory(
            structure=Product.PARENT, product_class=product_class, stockrecords=[]
        )
        ProductVariantAxis.objects.create(product=parent, attribute=attribute)
        for day in (datetime.date(2026, 5, 1), datetime.date(2026, 1, 20)):
            child = factories.ProductFactory(
                structure=Product.CHILD,
                parent=parent,
                product_class=None,
                categories=[],
            )
            child.attr.starts = day
            child.attr.save()

        keys = [v.key for v in parent.get_variant_axes().values_for_axis(0)]
        self.assertEqual(keys, ["2026-01-20", "2026-05-01"])

    def test_values_that_cannot_be_compared_fall_back_on_their_labels(self):
        axes = VariantAxes(
            [mock.Mock(name="axis")],
            [
                (mock.Mock(pk=1), (VariantAxisValue("a", "B", (1,)),)),
                (mock.Mock(pk=2), (VariantAxisValue("b", "A", ("x",)),)),
            ],
        )
        self.assertEqual([v.label for v in axes.values_for_axis(0)], ["A", "B"])

    def test_every_value_is_listed_once(self):
        parent, *_ = create_option_parent(
            {"size": ["S", "M"]}, [{"size": "S"}, {"size": "S"}, {"size": "M"}]
        )
        self.assertEqual(self.labels(parent), ["S", "M"])


class TestVariantAxisTypes(TestCase):
    ALLOWED = {
        "text",
        "integer",
        "float",
        "boolean",
        "date",
        "datetime",
        "option",
        "entity",
    }

    def test_only_types_that_tell_children_apart_are_allowed(self):
        self.assertEqual(set(ProductAttribute.VARIANT_AXIS_TYPES), self.ALLOWED)

    def test_other_types_cannot_be_an_axis(self):
        product_class = factories.ProductClassFactory()
        parent = factories.ProductFactory(
            structure=Product.PARENT, product_class=product_class, stockrecords=[]
        )
        for attribute_type in ("richtext", "multi_option", "file", "image"):
            attribute = product_class.attributes.create(
                name=attribute_type, code=attribute_type, type=attribute_type
            )
            self.assertFalse(attribute.can_be_variant_axis)
            with self.assertRaises(ValidationError, msg=attribute_type):
                ProductVariantAxis(product=parent, attribute=attribute).clean()

    def test_allowed_types_can_be_an_axis(self):
        product_class = factories.ProductClassFactory()
        parent = factories.ProductFactory(
            structure=Product.PARENT, product_class=product_class, stockrecords=[]
        )
        for attribute_type in self.ALLOWED:
            attribute = product_class.attributes.create(
                name=attribute_type, code=attribute_type, type=attribute_type
            )
            self.assertTrue(attribute.can_be_variant_axis)
            ProductVariantAxis(product=parent, attribute=attribute).clean()


class TestVariantValuesOfOtherTypes(TestCase):
    def labels(self, parent):
        return [v.label for v in parent.get_variant_axes().values_for_axis(0)]

    def keys(self, parent):
        return [v.key for v in parent.get_variant_axes().values_for_axis(0)]

    def test_a_boolean_axis(self):
        parent, _attributes, children = create_parent_with_children(
            ["gift"], [{"gift": True}, {"gift": False}], attribute_type="boolean"
        )
        axes = parent.get_variant_axes()

        self.assertTrue(axes.is_valid)
        self.assertEqual(self.keys(parent), ["0", "1"])
        self.assertEqual(self.labels(parent), ["No", "Yes"])
        self.assertEqual(axes.child_for(("1",)), children[0])
        self.assertEqual(axes.child_for(("0",)), children[1])

    def test_a_date_axis(self):
        parent, _attributes, children = create_parent_with_children(
            ["starts"],
            [
                {"starts": datetime.date(2026, 5, 1)},
                {"starts": datetime.date(2026, 1, 20)},
            ],
            attribute_type="date",
        )

        self.assertEqual(self.keys(parent), ["2026-01-20", "2026-05-01"])
        self.assertEqual(
            parent.get_variant_axes().child_for(("2026-05-01",)), children[0]
        )

    def test_the_key_of_a_datetime_is_the_same_in_every_time_zone(self):
        product_class = factories.ProductClassFactory()
        attribute = product_class.attributes.create(
            name="Starts", code="starts", type="datetime"
        )
        utc = datetime.datetime(2030, 1, 1, 12, 0, tzinfo=datetime.timezone.utc)
        amsterdam = utc.astimezone(zoneinfo.ZoneInfo("Europe/Amsterdam"))

        self.assertEqual(amsterdam.isoformat(), "2030-01-01T13:00:00+01:00")
        self.assertEqual(
            attribute.get_variant_axis_key(utc), "2030-01-01T12:00:00+00:00"
        )
        self.assertEqual(
            attribute.get_variant_axis_key(amsterdam),
            attribute.get_variant_axis_key(utc),
        )

    def test_a_label_is_stripped_like_its_key(self):
        parent, _attributes, _children = create_parent_with_children(
            ["size"], [{"size": " S "}]
        )
        value = parent.get_variant_axes().rows[0][1][0]

        self.assertEqual((value.key, value.label), ("S", "S"))

    def test_text_values_are_compared_as_written(self):
        parent, _attributes, _children = create_parent_with_children(
            ["size"], [{"size": "Red"}, {"size": "red"}]
        )

        self.assertTrue(parent.get_variant_axes().is_valid)
        self.assertEqual(self.keys(parent), ["Red", "red"])


class TestVariantAxesWhenTheDataChanges(TestCase):
    def test_an_attribute_that_can_no_longer_be_an_axis_gives_no_values(self):
        parent, attributes, _children = create_parent_with_children(
            ["size"], [{"size": "S"}, {"size": "M"}]
        )
        attributes["size"].type = "multi_option"
        attributes["size"].save()

        axes = parent.get_variant_axes()

        self.assertEqual([values for _c, values in axes.rows], [(None,), (None,)])
        self.assertFalse(axes.is_valid)
        self.assertIsNone(attributes["size"].get_variant_axis_key(["anything"]))

    def test_deleting_an_option_that_is_in_use_removes_the_value_of_the_children(self):
        parent, _attributes, options, _children = create_option_parent(
            {"size": ["S", "M"]}, [{"size": "S"}, {"size": "M"}]
        )
        options["size"]["M"].delete()

        axes = parent.get_variant_axes()

        self.assertEqual(
            [values for _c, values in axes.rows],
            [(axes.rows[0][1][0],), (None,)],
        )
        self.assertFalse(axes.is_valid)

    def test_no_children_is_not_valid_and_has_no_errors(self):
        parent, _attributes, _children = create_parent_with_children(["size"], [])
        axes = parent.get_variant_axes()

        self.assertFalse(axes.is_valid)
        self.assertEqual(axes.errors, [])

    def test_children_with_the_same_values_resolve_to_the_first(self):
        parent, _attributes, children = create_parent_with_children(
            ["size"], [{"size": "S"}, {"size": "S"}]
        )
        axes = parent.get_variant_axes()

        self.assertEqual(axes.child_for(("S",)), children[0])
        self.assertEqual(axes.problem_child_ids, {children[0].pk, children[1].pk})

    def test_an_attribute_can_be_an_axis_of_a_parent_once(self):
        parent, attributes, _children = create_parent_with_children(["size"], [])

        with self.assertRaises(ValidationError):
            ProductVariantAxis(
                product=parent, attribute=attributes["size"]
            ).full_clean()


def create_entity_parent(names, children, **kwargs):
    """
    Create a parent with an entity attribute ``colour`` as its axis, whose values
    are the (option group) instances with ``names``, and a child for every name
    in ``children`` (a name from ``names``, or None for no value).
    """
    product_class = factories.ProductClassFactory()
    attribute = product_class.attributes.create(
        name="Colour", code="colour", type="entity"
    )
    entities = {
        name: factories.AttributeOptionGroupFactory(name=name) for name in names
    }
    parent = factories.ProductFactory(
        structure=Product.PARENT, product_class=product_class, stockrecords=[], **kwargs
    )
    ProductVariantAxis.objects.create(product=parent, attribute=attribute)
    created = []
    for name in children:
        child = factories.ProductFactory(
            structure=Product.CHILD, parent=parent, product_class=None, categories=[]
        )
        if name is not None:
            child.attr.colour = entities[name]
            child.attr.save()
        created.append(child)
    return parent, attribute, entities, created


class TestEntityAxis(TestCase):
    def test_a_value_has_the_key_label_and_source_of_its_entity(self):
        parent, _attribute, entities, children = create_entity_parent(
            ["Red", "Blue"], ["Red", "Blue"]
        )
        axes = parent.get_variant_axes()
        red = axes.rows[0][1][0]

        self.assertTrue(axes.is_valid)
        self.assertEqual(
            red.key, "catalogue.attributeoptiongroup:%d" % entities["Red"].pk
        )
        self.assertEqual(red.label, "Red")
        self.assertEqual(red.source, entities["Red"])
        self.assertEqual(axes.child_for((red.key,)), children[0])

    def test_values_are_ordered_by_their_label(self):
        parent, *_ = create_entity_parent(
            ["Red", "Blue", "Green"], ["Red", "Green", "Blue"]
        )

        self.assertEqual(
            [v.label for v in parent.get_variant_axes().values_for_axis(0)],
            ["Blue", "Green", "Red"],
        )

    def test_the_same_entity_twice_is_a_duplicate(self):
        parent, *_ = create_entity_parent(["Red"], ["Red", "Red"])

        self.assertFalse(parent.get_variant_axes().is_valid)

    def test_a_deleted_entity_leaves_the_child_without_a_value(self):
        parent, _attribute, entities, _children = create_entity_parent(
            ["Red", "Blue"], ["Red", "Blue"]
        )
        entities["Blue"].delete()

        axes = parent.get_variant_axes()

        self.assertIsNone(axes.rows[1][1][0])
        self.assertFalse(axes.is_valid)

    def test_a_child_without_a_value_has_none(self):
        parent, *_ = create_entity_parent(["Red"], ["Red", None])

        self.assertIsNone(parent.get_variant_axes().rows[1][1][0])

    def test_the_key_of_something_that_is_not_a_model_is_none(self):
        _parent, attribute, _entities, _children = create_entity_parent([], [])

        self.assertIsNone(attribute.get_variant_axis_key("Red"))

    def test_the_entities_are_not_fetched_one_by_one(self):
        def queries(count):
            parent, *_ = create_entity_parent(
                ["Red"] * 1 + ["C%d" % i for i in range(count)],
                ["C%d" % i for i in range(count)],
            )
            with CaptureQueriesContext(connection) as context:
                parent.get_variant_axes()
            return len(context)

        self.assertEqual(queries(2), queries(8))


class TestNaturalSortKey(TestCase):
    def order(self, texts):
        return sorted(texts, key=natural_sort_key)

    def test_numbers_in_a_text_are_compared_by_their_value(self):
        self.assertEqual(self.order(["S10", "S2", "S20"]), ["S2", "S10", "S20"])
        self.assertEqual(
            self.order(["20 mm", "5 mm", "10 mm"]), ["5 mm", "10 mm", "20 mm"]
        )

    def test_case_is_ignored(self):
        self.assertEqual(self.order(["b", "A", "c"]), ["A", "b", "c"])

    def test_case_is_ignored_in_every_language(self):
        # "Straße".lower() is "straße", which sorts after "strassf" because "ß" comes
        # after every ASCII letter; "Straße".casefold() is "strasse", the same as
        # "strasse", so it sorts with it, before "strassf"
        self.assertEqual(
            self.order(["Straße", "strassf", "strasse"]),
            ["Straße", "strasse", "strassf"],
        )

    def test_text_that_is_only_a_number(self):
        self.assertEqual(self.order(["10", "9", "100"]), ["9", "10", "100"])

    def test_a_character_that_looks_like_a_digit_is_text_and_cannot_fail(self):
        # "²".isdigit() is true, but int("²") fails
        self.assertEqual(self.order(["²", "1", "a"]), ["1", "a", "²"])

    def test_digits_of_other_scripts_are_numbers(self):
        self.assertEqual(self.order(["x10", "x\u0663"]), ["x\u0663", "x10"])

    def test_it_is_not_an_order_for_labels_with_a_meaning(self):
        # Use an option attribute with a display order for sizes like these
        self.assertEqual(self.order(["XL", "M", "XS", "S"]), ["M", "S", "XL", "XS"])
