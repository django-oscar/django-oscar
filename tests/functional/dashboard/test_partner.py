from django.urls import reverse

from oscar.apps.partner import models
from oscar.core.loading import get_class, get_model
from oscar.core.compat import get_user_model
from oscar.test.testcases import WebTestCase

DashboardPermission = get_class("dashboard.permissions", "DashboardPermission")
User = get_user_model()
Country = get_model("address", "Country")


class TestPartnerAccessDashboard(WebTestCase):
    is_staff = True
    permissions = DashboardPermission.get("partner", "view_partner")

    def test_partner_access(self):
        url = reverse("dashboard:partner-list")
        list_page = self.get(url)
        self.assertEqual(list_page.status_code, 200)


class TestPartnerCreateUserDashboard(WebTestCase):
    is_staff = True
    permissions = [
        *DashboardPermission.get("partner", "view_partner"),
        *DashboardPermission.get(User._meta.app_label, "view_user", "add_user"),
    ]

    def test_allows_a_partner_user_to_be_created(self):
        partner = models.Partner.objects.create(name="Acme Ltd")

        url = reverse("dashboard:partner-list")
        list_page = self.get(url)
        detail_page = list_page.click("Manage partner and users")
        user_page = detail_page.click("Link a new user")
        form = user_page.forms["user_partner_form"]
        form["first_name"] = "Maik"
        form["last_name"] = "Hoepfel"
        form["email"] = "maik@gmail.com"
        form["password1"] = "helloworld"
        form["password2"] = "helloworld"
        form.submit()

        self.assertEqual(1, partner.users.all().count())


class TestPartnerNameUniquenessDashboard(WebTestCase):
    is_staff = True
    permissions = DashboardPermission.get("partner", "view_partner", "add_partner")

    def setUp(self):
        super().setUp()
        self.country = Country.objects.create(iso_3166_1_a2="GB", name="United Kingdom")

    def _name_form(self, page):
        return next(form for form in page.forms.values() if "name" in form.fields)

    def _submit_create(self, name):
        page = self.get(reverse("dashboard:partner-create"))
        form = self._name_form(page)
        form["name"] = name
        return form.submit()

    def _submit_manage(self, partner, name):
        page = self.get(reverse("dashboard:partner-manage", kwargs={"pk": partner.pk}))
        form = self._name_form(page)
        form["name"] = name
        form["line1"] = "1 Test Street"
        form["postcode"] = "N1 7RR"
        form["country"] = self.country.pk
        return form.submit()

    def test_create_with_new_name_works(self):
        models.Partner.objects.create(name="Book Partner")
        response = self._submit_create("Music Partner")
        self.assertIsRedirect(response, reverse("dashboard:partner-list"))
        self.assertTrue(models.Partner.objects.filter(name="Music Partner").exists())

    def test_create_with_duplicate_name_is_rejected(self):
        models.Partner.objects.create(name="Book Partner")
        response = self._submit_create("Book Partner")
        self.assertEqual(response.status_code, 200)
        self.assertIn("name", response.context["form"].errors)
        self.assertEqual(models.Partner.objects.filter(name="Book Partner").count(), 1)

    def test_create_with_duplicate_name_in_other_case_is_rejected(self):
        models.Partner.objects.create(name="Book Partner")
        response = self._submit_create("  book PARTNER ")
        self.assertEqual(response.status_code, 200)
        self.assertIn("name", response.context["form"].errors)
        self.assertEqual(models.Partner.objects.count(), 1)

    def test_editing_partner_keeping_its_own_name_works(self):
        partner = models.Partner.objects.create(name="Book Partner")
        response = self._submit_manage(partner, "Book Partner")
        self.assertIsRedirect(response, reverse("dashboard:partner-list"))
        partner.refresh_from_db()
        self.assertEqual(partner.name, "Book Partner")
        self.assertEqual(partner.primary_address.line1, "1 Test Street")

    def test_renaming_partner_to_another_partners_name_is_rejected(self):
        models.Partner.objects.create(name="Book Partner")
        partner = models.Partner.objects.create(name="Music Partner")
        response = self._submit_manage(partner, "book partner")
        self.assertEqual(response.status_code, 200)
        self.assertIn("name", response.context["form"].errors)
        partner.refresh_from_db()
        self.assertEqual(partner.name, "Music Partner")

    def test_editing_partner_with_existing_duplicate_name_works(self):
        # Shops may already have duplicate names from before this validation.
        models.Partner.objects.create(name="Book Partner")
        partner = models.Partner.objects.create(name="Book Partner")
        response = self._submit_manage(partner, "Book Partner")
        self.assertIsRedirect(response, reverse("dashboard:partner-list"))
        partner.refresh_from_db()
        self.assertEqual(partner.primary_address.line1, "1 Test Street")
