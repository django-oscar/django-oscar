from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from oscar.test.factories import create_product
from oscar.test.factories.offer import (
    BenefitFactory,
    ConditionalOfferFactory,
    ConditionFactory,
    RangeFactory,
)
from oscar.test.testcases import WebTestCase


class TestTheOfferListPage(WebTestCase):
    def test_exists(self):
        response = self.app.get("/offers/")
        self.assertEqual(200, response.status_code)


class TestOfferDetailsPageWithUnicodeSlug(TestCase):
    def setUp(self):
        self.slug = "Ûul-wįth-weird-chars"
        self.offer = ConditionalOfferFactory(
            condition=ConditionFactory(), benefit=BenefitFactory(), slug=self.slug
        )

    def test_url_with_unicode_characters(self):
        response = self.client.get(f"/offers/{self.slug}/")
        self.assertEqual(200, response.status_code)


class TestRangeDetailsPageWithUnicodeSlug(TestCase):
    def setUp(self):
        self.slug = "Ûul-wįth-weird-chars"
        self.range = RangeFactory(slug=self.slug, is_public=True)

    def test_url_with_unicode_characters(self):
        response = self.client.get(f"/catalogue/ranges/{self.slug}/")
        self.assertEqual(200, response.status_code)


class TestBenefitDescription(TestCase):
    """
    Tests Benefit description fallback for missing value.
    """

    def test_description_returns_fallback_if_range_is_none(self):
        benefit = BenefitFactory(type="Percentage", value=10, range=None)
        self.assertIsNone(benefit.description)


class TestOfferPagesQueryCount(TestCase):
    def setUp(self):
        self.range = RangeFactory(
            products=[create_product(), self.create_parent("Parent")], is_public=True
        )
        self.offer = ConditionalOfferFactory(
            condition__range=self.range, benefit__range=self.range
        )

    def create_parent(self, title):
        parent = create_product(title=title, structure="parent")
        for i in range(3):
            create_product(
                title="%s child %d" % (title, i),
                parent=parent,
                price=10,
                num_in_stock=5,
            )
        return parent

    def assert_query_count_does_not_grow(self, url):
        self.client.get(url)
        with CaptureQueriesContext(connection) as before:
            self.client.get(url)

        new_products = [create_product(title="New %d" % i) for i in range(4)]
        new_products += [self.create_parent("New parent %d" % i) for i in range(4)]
        for product in new_products:
            self.range.add_product(product)

        with self.assertNumQueries(len(before)):
            response = self.client.get(url)
        for product in new_products:
            self.assertContains(response, product.title)

    def test_offer_list_page(self):
        self.assert_query_count_does_not_grow(reverse("offer:list"))

    def test_offer_detail_page(self):
        self.assert_query_count_does_not_grow(self.offer.get_absolute_url())

    def test_range_detail_page(self):
        self.assert_query_count_does_not_grow(self.range.get_absolute_url())
