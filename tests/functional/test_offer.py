from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse

from oscar.apps.offer.admin import BenefitAdmin, ConditionAdmin
from oscar.core.loading import get_model
from oscar.test.factories import UserFactory
from oscar.test.factories.offer import (
    BenefitFactory,
    ConditionalOfferFactory,
    ConditionFactory,
    RangeFactory,
)
from oscar.test.testcases import WebTestCase

Benefit = get_model("offer", "Benefit")
Condition = get_model("offer", "Condition")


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


class TestOfferAdmin(TestCase):
    def setUp(self):
        self.client.force_login(UserFactory(is_staff=True, is_superuser=True))

    def test_condition_or_benefit_needs_a_type_or_a_custom_class(self):
        for factory, url_name in (
            (ConditionFactory, "admin:offer_condition_change"),
            (BenefitFactory, "admin:offer_benefit_change"),
        ):
            with self.subTest(url_name):
                obj = factory()
                response = self.client.post(
                    reverse(url_name, args=(obj.pk,)), {"type": "", "proxy_class": ""}
                )
                self.assertContains(
                    response, "Please either choose a type OR enter a custom class"
                )
                obj.refresh_from_db()
                self.assertTrue(obj.type)

    def test_model_validation_needs_a_type_or_a_custom_class(self):
        for model in (Condition, Benefit):
            with self.subTest(model.__name__):
                with self.assertRaisesMessage(
                    ValidationError,
                    "Please either choose a type OR enter a custom class",
                ):
                    model().full_clean()
                model(proxy_class="path.to.CustomClass").full_clean()

    def test_type_can_be_read_only(self):
        for admin_class, factory, url_name in (
            (ConditionAdmin, ConditionFactory, "admin:offer_condition_change"),
            (BenefitAdmin, BenefitFactory, "admin:offer_benefit_change"),
        ):
            with self.subTest(url_name):
                obj = factory()
                with patch.object(admin_class, "readonly_fields", ("type",)):
                    response = self.client.post(
                        reverse(url_name, args=(obj.pk,)),
                        {"range": obj.range.pk, "value": "3"},
                    )
                self.assertEqual(response.status_code, 302)
                obj.refresh_from_db()
                self.assertEqual(obj.value, 3)

    def test_existing_condition_or_benefit_without_a_type_can_be_repaired(self):
        for model, new_type, url_name in (
            (Condition, Condition.COUNT, "admin:offer_condition_change"),
            (Benefit, Benefit.FIXED_PRICE, "admin:offer_benefit_change"),
        ):
            with self.subTest(url_name):
                obj = model.objects.create()
                url = reverse(url_name, args=(obj.pk,))
                self.assertContains(self.client.get(url), "object (%d)" % obj.pk)

                data = {"type": new_type, "value": "2"}
                if model is Condition:
                    data["range"] = RangeFactory().pk
                self.assertEqual(self.client.post(url, data).status_code, 302)
                obj.refresh_from_db()
                self.assertEqual(obj.type, new_type)
