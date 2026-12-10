from django.contrib.messages import get_messages
from django.test import TestCase
from django.urls import reverse

from tests.integration.catalogue.test_variant_axes import (
    create_option_parent,
    create_parent_with_children,
)


class TestAddToBasketWithVariantAxes(TestCase):
    """Adding a variant to the basket by its axes, through the basket:add view."""

    def setUp(self):
        self.parent, _attributes, self.options, self.children = create_option_parent(
            {"colour": ["Red", "Blue"], "size": ["Small", "Large"]},
            [
                {"colour": "Red", "size": "Small"},
                {"colour": "Red", "size": "Large"},
                {"colour": "Blue", "size": "Small"},
            ],
        )
        self.url = reverse("basket:add", kwargs={"pk": self.parent.pk})

    def key(self, axis, label):
        return str(self.options[axis][label].pk)

    def post(self, **params):
        params.setdefault("quantity", 1)
        response = self.client.post(self.url, params, follow=True)
        return response, response.context["basket"].all_lines()

    def test_the_selection_adds_the_variant_to_the_basket(self):
        response, lines = self.post(
            variant_colour=self.key("colour", "Blue"),
            variant_size=self.key("size", "Small"),
        )

        self.assertEqual([line.product for line in lines], [self.children[2]])
        self.assertEqual(lines[0].quantity, 1)
        self.assertEqual(response.status_code, 200)

    def test_the_selection_wins_over_a_stale_child_id(self):
        _response, lines = self.post(
            child_id=self.children[0].id,
            variant_colour=self.key("colour", "Blue"),
            variant_size=self.key("size", "Small"),
        )

        self.assertEqual([line.product for line in lines], [self.children[2]])

    def test_a_combination_that_does_not_exist_adds_nothing(self):
        response, lines = self.post(
            variant_colour=self.key("colour", "Blue"),
            variant_size=self.key("size", "Large"),
        )

        self.assertEqual(len(lines), 0)
        messages = [str(message) for message in get_messages(response.wsgi_request)]
        self.assertTrue(messages)

    def test_a_label_instead_of_a_key_adds_nothing(self):
        _response, lines = self.post(variant_colour="Blue", variant_size="Small")

        self.assertEqual(len(lines), 0)

    def test_an_incomplete_selection_adds_nothing(self):
        _response, lines = self.post(variant_colour=self.key("colour", "Red"))

        self.assertEqual(len(lines), 0)

    def test_a_child_id_alone_still_adds_the_variant(self):
        _response, lines = self.post(child_id=self.children[1].id)

        self.assertEqual([line.product for line in lines], [self.children[1]])

    def test_a_variant_that_is_sold_out_is_not_added(self):
        self.children[0].stockrecords.update(num_in_stock=0)
        _response, lines = self.post(
            variant_colour=self.key("colour", "Red"),
            variant_size=self.key("size", "Small"),
        )

        self.assertEqual(len(lines), 0)

    def test_the_same_variant_twice_is_one_line(self):
        params = {
            "variant_colour": self.key("colour", "Red"),
            "variant_size": self.key("size", "Large"),
        }
        self.post(**params)
        _response, lines = self.post(**params)

        self.assertEqual(len(lines), 1)
        self.assertEqual(lines[0].quantity, 2)


class TestAddToBasketOfAParentWithoutAxes(TestCase):
    def test_the_single_select_still_works(self):
        parent, _attributes, children = create_parent_with_children(
            ["size"], [{"size": "S"}, {"size": "S"}]  # not told apart: no axes are used
        )
        url = reverse("basket:add", kwargs={"pk": parent.pk})

        response = self.client.post(
            url, {"child_id": children[1].id, "quantity": 1}, follow=True
        )

        lines = response.context["basket"].all_lines()
        self.assertEqual([line.product for line in lines], [children[1]])
