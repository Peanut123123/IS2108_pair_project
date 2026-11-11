from django.test import TestCase
from django.urls import reverse
from django.contrib.auth import get_user_model

from .models import Dish, Option, OptionGroup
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

class OptionPagesTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.staff = User.objects.create_user("staff1", password="Staff#2026", is_staff=True)
        self.customer = User.objects.create_user("cust1", password="Cust#2026")
        self.dish = Dish.objects.create(name="Burrito", base_price="9.50")
        self.group = OptionGroup.objects.create(
            dish=self.dish, name="Protein", min_choices=1, max_choices=1
        )

    def test_customer_blocked_from_option_pages(self):
        self.client.force_login(self.customer)
        urls = [
            reverse("menu:dish_options", args=[self.dish.pk]),
            reverse("menu:group_create", args=[self.dish.pk]),
            reverse("menu:option_create", args=[self.group.pk]),
        ]
        for url in urls:
            self.assertEqual(self.client.get(url).status_code, 302)

    def test_staff_can_create_group(self):
        self.client.force_login(self.staff)
        self.client.post(reverse("menu:group_create", args=[self.dish.pk]), {
            "name": "Sauce", "min_choices": 0, "max_choices": 2,
        })
        self.assertTrue(OptionGroup.objects.filter(dish=self.dish, name="Sauce").exists())

    def test_max_less_than_min_rejected(self):
        self.client.force_login(self.staff)
        self.client.post(reverse("menu:group_create", args=[self.dish.pk]), {
            "name": "Fillings", "min_choices": 3, "max_choices": 1,
        })
        self.assertFalse(OptionGroup.objects.filter(name="Fillings").exists())

    def test_duplicate_group_name_shows_error_not_crash(self):
        self.client.force_login(self.staff)
        r = self.client.post(reverse("menu:group_create", args=[self.dish.pk]), {
            "name": "protein", "min_choices": 0, "max_choices": 1,
        })
        self.assertEqual(r.status_code, 200)
        self.assertEqual(OptionGroup.objects.filter(dish=self.dish).count(), 1)

    def test_staff_can_create_option(self):
        self.client.force_login(self.staff)
        self.client.post(reverse("menu:option_create", args=[self.group.pk]), {
            "name": "Chicken", "extra_price": "0.00", "is_available": "on",
        })
        self.assertTrue(Option.objects.filter(group=self.group, name="Chicken").exists())

    def test_toggle_option(self):
        option = Option.objects.create(group=self.group, name="Beef")
        self.client.force_login(self.staff)
        self.client.post(reverse("menu:option_toggle", args=[option.pk]))
        option.refresh_from_db()
        self.assertFalse(option.is_available)