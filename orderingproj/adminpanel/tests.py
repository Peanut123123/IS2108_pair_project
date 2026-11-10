from django.test import TestCase
from django.urls import reverse
from django.contrib.auth import get_user_model

# Create your tests here.
class StaffAccessTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.staff = User.objects.create_user("staff1", password="Staff#2026", is_staff=True)
        self.customer = User.objects.create_user("cust1", password="Cust#2026")

    def test_anonymous_redirected_to_staff_login(self):
        r = self.client.get(reverse("adminpanel:dashboard"))
        self.assertRedirects(r, f"{reverse('adminpanel:login')}?next={reverse('adminpanel:dashboard')}")

    def test_customer_cannot_log_in(self):
        r = self.client.post(reverse("adminpanel:login"), {"username": "cust1", "password": "Cust#2026"})
        self.assertEqual(r.status_code, 200)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_customer_blocked_from_dashboard(self):
        self.client.force_login(self.customer)
        r = self.client.get(reverse("adminpanel:dashboard"))
        self.assertEqual(r.status_code, 302)

    def test_staff_can_log_in_and_view_dashboard(self):
        r = self.client.post(reverse("adminpanel:login"), {"username": "staff1", "password": "Staff#2026"})
        self.assertRedirects(r, reverse("adminpanel:dashboard"))