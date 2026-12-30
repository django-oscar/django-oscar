from decimal import Decimal as D
from unittest import mock

from django.db.models.query import QuerySet
from django.test import TestCase

from oscar.apps.analytics.models import ProductRecord, UserRecord
from oscar.apps.basket.signals import basket_addition
from oscar.apps.order.signals import order_placed
from oscar.test.factories import OrderFactory, ProductFactory, UserFactory


def another_request_creates_the_record_first(model):
    """
    Make the first update() of the model find no record, as if another request
    created that record right after this one looked for it.
    """
    update = QuerySet.update
    missed = []

    def late_update(queryset, **kwargs):
        if queryset.model is model and not missed:
            missed.append(True)
            return 0
        return update(queryset, **kwargs)

    return mock.patch.object(QuerySet, "update", late_update)


class TestCountersWhenAnotherRequestCreatesTheRecordFirst(TestCase):
    # TestCase runs each test in a transaction, like ATOMIC_REQUESTS does

    def setUp(self):
        self.user = UserFactory()
        self.product = ProductFactory()

    def test_product_page(self):
        ProductRecord.objects.create(product=self.product, num_views=1)
        with another_request_creates_the_record_first(ProductRecord):
            response = self.client.get(self.product.get_absolute_url())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(ProductRecord.objects.get().num_views, 2)

    def test_basket_addition(self):
        UserRecord.objects.create(user=self.user, num_basket_additions=1)
        with another_request_creates_the_record_first(UserRecord):
            basket_addition.send(sender=None, product=self.product, user=self.user)
        self.assertEqual(UserRecord.objects.get().num_basket_additions, 2)

    def test_order_placed(self):
        order = OrderFactory(user=self.user, total_incl_tax=D("10.00"))
        UserRecord.objects.create(user=self.user, num_product_views=1)
        with another_request_creates_the_record_first(UserRecord):
            order_placed.send(sender=None, order=order, user=self.user)
        record = UserRecord.objects.get()
        self.assertEqual(record.num_product_views, 1)
        self.assertEqual(record.num_orders, 1)
        self.assertEqual(record.total_spent, D("10.00"))
