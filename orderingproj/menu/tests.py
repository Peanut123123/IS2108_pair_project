from django.test import TestCase
from django.urls import reverse
from django.contrib.auth import get_user_model

from .models import Dish
# Create your tests here.
class MenuStaffTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.staff = User.objects.create_user("staff1", password="Staff#2026", is_staff=True)
        self.customer = User.objects.create_user("cust1", password="Cust#2026")
        self.dish = Dish.objects.create(name="Burrito", base_price="9.50")

    def test_customer_blocked_from_menu_pages(self):
        self.client.force_login(self.customer)
        self.assertEqual(self.client.get(reverse("menu:dish_list")).status_code, 302)

    def test_staff_can_see_menu(self):
        self.client.force_login(self.staff)
        r = self.client.get(reverse("menu:dish_list"))
        self.assertContains(r, "Burrito")

    def test_staff_can_create_dish(self):
        self.client.force_login(self.staff)
        self.client.post(reverse("menu:dish_create"), {
            "name": "Kebab", "description": "", "category": "main",
            "base_price": "8.00", "prep_time_minutes": "5", "is_available": "on",
        })
        self.assertTrue(Dish.objects.filter(name="Kebab").exists())

    def test_prep_time_must_be_at_least_one(self):
        self.client.force_login(self.staff)
        self.client.post(reverse("menu:dish_create"), {
            "name": "Soup", "description": "", "category": "side",
            "base_price": "3.00", "prep_time_minutes": "0", "is_available": "on",
        })
        self.assertFalse(Dish.objects.filter(name="Soup").exists())

    def test_toggle_marks_sold_out(self):
        self.client.force_login(self.staff)
        self.client.post(reverse("menu:dish_toggle", args=[self.dish.pk]))
        self.dish.refresh_from_db()
        self.assertFalse(self.dish.is_available)