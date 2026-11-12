from django.test import TestCase
from django.urls import reverse
from django.contrib.auth import get_user_model

from unittest.mock import patch

from orders.models import Order, OrderItem
from . import ml

from .models import Dish, Option, OptionGroup

FAKE_RULES = [
    {"antecedents": ("Kebab",), "consequent": "Fries", "support": 0.26, "confidence": 0.67, "lift": 1.9},
    {"antecedents": ("Kebab",), "consequent": "Bottled Water", "support": 0.10, "confidence": 0.40, "lift": 1.3},
    {"antecedents": ("Kebab",), "consequent": "Nachos", "support": 0.08, "confidence": 0.35, "lift": 1.2},
    {"antecedents": ("Kebab",), "consequent": "Iced Lemon Tea", "support": 0.07, "confidence": 0.33, "lift": 1.15},
]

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

class SuggestAddonsTests(TestCase):
    def setUp(self):
        for name, category in [
            ("Burrito", "main"), ("Kebab", "main"),
            ("Fries", "side"), ("Nachos", "side"),
            ("Iced Lemon Tea", "drink"), ("Bottled Water", "drink"),
        ]:
            Dish.objects.create(name=name, category=category, base_price="3.00")

    @patch("menu.ml.load_rules", return_value=FAKE_RULES)
    def test_returns_at_most_limit_best_lift_first(self, _):
        self.assertEqual(len(ml.suggest_addons(["Kebab"], limit=2)), 2)
        result = ml.suggest_addons(["Kebab"])
        self.assertEqual(len(result), 3)
        self.assertEqual(result[0], "Fries")

    @patch("menu.ml.load_rules", return_value=FAKE_RULES)
    def test_never_suggests_items_already_in_cart(self, _):
        result = ml.suggest_addons(["Kebab", "Fries"])
        self.assertNotIn("Fries", result)
        self.assertNotIn("Kebab", result)

    @patch("menu.ml.load_rules", return_value=FAKE_RULES)
    def test_never_suggests_sold_out_items(self, _):
        Dish.objects.filter(name="Fries").update(is_available=False)
        self.assertNotIn("Fries", ml.suggest_addons(["Kebab"]))

    @patch("menu.ml.load_rules", return_value=None)
    def test_falls_back_to_best_sellers_when_rules_missing(self, _):
        order = Order.objects.create(total="20.00", estimated_wait_minutes=10)
        nachos = Dish.objects.get(name="Nachos")
        fries = Dish.objects.get(name="Fries")
        OrderItem.objects.create(order=order, dish_id=nachos.pk, dish_name="Nachos", price_at_order="3.00", quantity=5)
        OrderItem.objects.create(order=order, dish_id=fries.pk, dish_name="Fries", price_at_order="3.00", quantity=2)
        result = ml.suggest_addons(["Kebab"])
        self.assertEqual(result[0], "Nachos")
        self.assertEqual(result[1], "Fries")

    @patch("menu.ml.load_rules", return_value=FAKE_RULES)
    def test_falls_back_when_no_rule_matches_the_cart(self, _):
        result = ml.suggest_addons(["Burrito"])      # the fake rules only cover Kebab
        self.assertTrue(len(result) > 0)
        self.assertTrue(set(result) <= {"Fries", "Nachos", "Iced Lemon Tea", "Bottled Water"})

    @patch("menu.ml.load_rules", side_effect=RuntimeError("boom"))
    def test_never_raises(self, _):
        self.assertEqual(ml.suggest_addons(["Kebab"]), [])

    def test_real_rules_file_loads(self):
        rules = ml.load_rules()
        self.assertTrue(len(rules) > 0)
        self.assertIn("antecedents", rules[0])