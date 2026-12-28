import csv
import datetime

from django.test import TestCase
from datetime import timezone
from freezegun import freeze_time

from oscar.apps.basket.reports import (
    OpenBasketReportGenerator,
    SubmittedBasketReportGenerator,
)
from oscar.core.loading import get_model
from oscar.test.factories import BasketFactory, UserFactory

Basket = get_model("basket", "Basket")


class TestBasketReports(TestCase):
    def setUp(self) -> None:
        BasketFactory.create_batch(5, status=Basket.OPEN)
        BasketFactory.create_batch(6, status=Basket.SUBMITTED)

    def test_open_report_doesnt_error(self):
        data = {
            "start_date": datetime.date(2012, 5, 1),
            "end_date": datetime.date(2012, 5, 17),
            "formatter": "CSV",
        }
        generator = OpenBasketReportGenerator(**data)
        generator.generate()

    def test_open_report_queryset(self):
        generator = OpenBasketReportGenerator()
        assert generator.queryset.count() == 5

    @freeze_time("2020-05-02")
    def test_open_report_filtering_by_date_range(self):
        BasketFactory.create(status=Basket.OPEN)
        data = {
            "start_date": datetime.date(2020, 5, 1),
            "end_date": datetime.date(2020, 6, 1),
            "formatter": "CSV",
        }
        generator = OpenBasketReportGenerator(**data)
        assert generator.queryset.count() == 1

    def test_submitted_report_doesnt_error(self):
        data = {
            "start_date": datetime.date(2012, 5, 1),
            "end_date": datetime.date(2012, 5, 17),
            "formatter": "CSV",
        }
        generator = SubmittedBasketReportGenerator(**data)
        generator.generate()

    def test_submitted_report_queryset(self):
        generator = SubmittedBasketReportGenerator()
        assert generator.queryset.count() == 6

    def test_submitted_report_filtering_by_date_range(self):
        date_submitted = datetime.datetime(2020, 7, 3).replace(tzinfo=timezone.utc)
        BasketFactory.create(status=Basket.SUBMITTED, date_submitted=date_submitted)
        data = {
            "start_date": datetime.date(2020, 7, 1),
            "end_date": datetime.date(2020, 8, 1),
            "formatter": "CSV",
        }
        generator = SubmittedBasketReportGenerator(**data)
        assert generator.queryset.count() == 1


class TestBasketReportTimeColumns(TestCase):
    created = datetime.datetime(2020, 7, 1, 12, tzinfo=timezone.utc)

    def create_basket(self, **kwargs):
        with freeze_time(self.created):
            return BasketFactory(**kwargs)

    def last_column(self, generator_class):
        response = generator_class(formatter="CSV").generate()
        rows = list(csv.reader(response.content.decode("utf-8").splitlines()))
        return [row[-1] for row in rows[1:]]

    def test_open_report_formats_time_since_creation(self):
        self.create_basket(status=Basket.OPEN, owner=UserFactory())
        self.create_basket(status=Basket.OPEN, owner=None)
        with freeze_time(self.created + datetime.timedelta(days=3, seconds=5)):
            self.assertEqual(
                self.last_column(OpenBasketReportGenerator), ["3 days", "3 days"]
            )

    def test_submitted_report_formats_time_before_submit(self):
        self.create_basket(
            status=Basket.SUBMITTED,
            date_submitted=self.created + datetime.timedelta(days=3, seconds=5),
        )
        self.create_basket(status=Basket.SUBMITTED, date_submitted=None)
        self.assertCountEqual(
            self.last_column(SubmittedBasketReportGenerator), ["3 days", ""]
        )
