import datetime

from django.urls import reverse

from oscar.core.loading import get_class, get_model
from oscar.test.factories import BasketFactory
from oscar.test.testcases import WebTestCase

Basket = get_model("basket", "Basket")
DashboardPermission = get_class("dashboard.permissions", "DashboardPermission")


class ReportsDashboardTests(WebTestCase):
    is_staff = True
    permissions = DashboardPermission.get("analytics", "view_userrecord")

    def test_dashboard_is_accessible_to_staff(self):
        url = reverse("dashboard:reports-index")
        response = self.get(url)
        self.assertIsOk(response)

    def test_conditional_offers_no_date_range(self):
        url = reverse("dashboard:reports-index")
        response = self.get(url)

        response.forms["generate_report_form"]["report_type"] = "conditional-offers"
        response.forms["generate_report_form"].submit()
        self.assertIsOk(response)

    def test_conditional_offers_with_date_range_is_rejected(self):
        url = reverse("dashboard:reports-index")
        response = self.get(url)

        response.forms["generate_report_form"]["report_type"] = "conditional-offers"
        response.forms["generate_report_form"]["date_from"] = "2017-01-01"
        response.forms["generate_report_form"]["date_to"] = "2017-12-31"
        response = response.forms["generate_report_form"].submit()
        self.assertIsOk(response)
        self.assertContains(response, "can&#x27;t be used with the")

    def test_orders_with_date_range(self):
        url = reverse("dashboard:reports-index")
        response = self.get(url)

        response.forms["generate_report_form"]["report_type"] = "order_report"
        response.forms["generate_report_form"]["date_from"] = "2017-01-01"
        response.forms["generate_report_form"]["date_to"] = "2017-12-31"
        response = response.forms["generate_report_form"].submit()
        self.assertIsOk(response)
        self.assertNotContains(response, "can&#x27;t be used with the")

    def test_orders_with_date_range_download(self):
        url = reverse("dashboard:reports-index")
        response = self.get(url)

        response.forms["generate_report_form"]["report_type"] = "order_report"
        response.forms["generate_report_form"]["date_from"] = "2017-01-01"
        response.forms["generate_report_form"]["date_to"] = "2017-12-31"
        response.forms["generate_report_form"]["download"] = "true"
        response = response.forms["generate_report_form"].submit()
        self.assertIsOk(response)
        self.assertEqual(response.content_type, "text/csv")

    def test_submitted_baskets_show_readable_time_before_submit(self):
        basket = BasketFactory(status=Basket.SUBMITTED)
        basket.date_submitted = basket.date_created + datetime.timedelta(
            days=3, seconds=5
        )
        basket.save()
        response = self.get(
            reverse("dashboard:reports-index"),
            params={"report_type": "submitted_baskets"},
        )
        self.assertContains(response, "<td>3 days</td>", html=True)
