from decimal import Decimal

from django.test import TestCase
from django.urls import reverse
from django.contrib.auth import get_user_model

from menu.models import Dish, Option, OptionGroup
from orders.models import Order, OrderItem, OrderItemChoice
from .models import DishIngredient, Ingredient, OptionIngredient, StockMovement
from .services import deduct_stock, restore_stock


class StockTests(TestCase):
    def setUp(self):
        self.burrito = Dish.objects.create(name="Burrito", base_price="9.00")
        group = OptionGroup.objects.create(dish=self.burrito, name="Protein")
        self.chicken_opt = Option.objects.create(group=group, name="Chicken")
        self.fries = Dish.objects.create(name="Fries", category="side", base_price="3.00")
        self.kebab = Dish.objects.create(name="Kebab", base_price="8.00")   # no recipe recorded

        self.chicken = Ingredient.objects.create(name="Chicken", unit="g", stock_quantity="1000")
        self.potato = Ingredient.objects.create(name="Potato", unit="g", stock_quantity="500")
        OptionIngredient.objects.create(option=self.chicken_opt, ingredient=self.chicken, quantity="100")
        DishIngredient.objects.create(dish=self.fries, ingredient=self.potato, quantity="150")

    def make_order(self, burritos=2, fries=1):
        order = Order.objects.create(total="20.00", estimated_wait_minutes=10)
        if burritos:
            item = OrderItem.objects.create(
                order=order, dish_id=self.burrito.pk, dish_name="Burrito",
                price_at_order="9.00", quantity=burritos)
            OrderItemChoice.objects.create(item=item, group_name="Protein", option_name="Chicken")
        if fries:
            OrderItem.objects.create(
                order=order, dish_id=self.fries.pk, dish_name="Fries",
                price_at_order="3.00", quantity=fries)
        return order

    def stock(self, ingredient):
        ingredient.refresh_from_db()
        return ingredient.stock_quantity

    def test_deduct_uses_option_and_dish_ingredients(self):
        deduct_stock(self.make_order())
        self.assertEqual(self.stock(self.chicken), Decimal("800"))   # 2 burritos x 100 g
        self.assertEqual(self.stock(self.potato), Decimal("350"))    # 1 fries x 150 g

    def test_deduct_twice_only_counts_once(self):
        order = self.make_order()
        deduct_stock(order)
        deduct_stock(order)
        self.assertEqual(self.stock(self.chicken), Decimal("800"))

    def test_restore_gives_stock_back_once(self):
        order = self.make_order()
        deduct_stock(order)
        restore_stock(order)
        restore_stock(order)
        self.assertEqual(self.stock(self.chicken), Decimal("1000"))
        self.assertEqual(self.stock(self.potato), Decimal("500"))

    def test_restore_without_deduction_changes_nothing(self):
        restore_stock(self.make_order())
        self.assertEqual(self.stock(self.chicken), Decimal("1000"))
        self.assertFalse(StockMovement.objects.exists())

    def test_order_with_no_recipe_is_safe(self):
        order = Order.objects.create(total="8.00", estimated_wait_minutes=10)
        OrderItem.objects.create(order=order, dish_id=self.kebab.pk, dish_name="Kebab",
                                 price_at_order="8.00", quantity=1)
        deduct_stock(order)
        restore_stock(order)
        self.assertFalse(StockMovement.objects.exists())

    def test_empty_ingredient_marks_option_sold_out(self):
        Ingredient.objects.filter(pk=self.chicken.pk).update(stock_quantity="150")
        deduct_stock(self.make_order(burritos=2))        # needs 200 g
        self.chicken_opt.refresh_from_db()
        self.assertFalse(self.chicken_opt.is_available)

class StaffPageTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.staff = User.objects.create_user("staff1", password="Staff#2026", is_staff=True)
        self.shopper = User.objects.create_user("cust1", password="Cust#2026")
        self.client.force_login(self.staff)
        self.potato = Ingredient.objects.create(
            name="Potato", unit="g", stock_quantity="5", low_stock_threshold="10")
        self.fries = Dish.objects.create(name="Fries", category="side", base_price="3.00")
        group = OptionGroup.objects.create(dish=self.fries, name="Seasoning")
        self.salt = Option.objects.create(group=group, name="Salt")

    def test_non_staff_redirected(self):
        self.client.logout()
        self.client.force_login(self.shopper)
        self.assertEqual(self.client.get(reverse("inventory:ingredient_list")).status_code, 302)

    def test_list_flags_low_stock(self):
        r = self.client.get(reverse("inventory:ingredient_list"))
        self.assertContains(r, "LOW")

    def test_new_ingredient_starts_at_zero(self):
        self.client.post(reverse("inventory:ingredient_create"),
                         {"name": "Cheese", "unit": "g", "low_stock_threshold": "50"})
        self.assertEqual(Ingredient.objects.get(name="Cheese").stock_quantity, Decimal("0"))

    def test_restock_adds_stock_and_logs_it(self):
        self.client.post(reverse("inventory:ingredient_restock", args=[self.potato.pk]), {"quantity": "20"})
        self.potato.refresh_from_db()
        self.assertEqual(self.potato.stock_quantity, Decimal("25"))
        move = StockMovement.objects.get()
        self.assertEqual(move.reason, StockMovement.RESTOCK)
        self.assertEqual(move.change, Decimal("20"))

    def test_restock_rejects_zero(self):
        r = self.client.post(reverse("inventory:ingredient_restock", args=[self.potato.pk]), {"quantity": "0"})
        self.assertEqual(r.status_code, 200)
        self.potato.refresh_from_db()
        self.assertEqual(self.potato.stock_quantity, Decimal("5"))
        self.assertFalse(StockMovement.objects.exists())

    def test_add_dish_ingredient_and_reject_duplicate(self):
        url = reverse("inventory:dish_use_add", args=[self.fries.pk])
        self.client.post(url, {"ingredient": self.potato.pk, "quantity": "150"})
        r = self.client.post(url, {"ingredient": self.potato.pk, "quantity": "100"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(DishIngredient.objects.filter(dish=self.fries).count(), 1)

    def test_add_option_ingredient(self):
        self.client.post(reverse("inventory:option_use_add", args=[self.salt.pk]),
                         {"ingredient": self.potato.pk, "quantity": "2"})
        self.assertTrue(OptionIngredient.objects.filter(option=self.salt).exists())

    def test_remove_use_is_post_only(self):
        use = DishIngredient.objects.create(dish=self.fries, ingredient=self.potato, quantity="150")
        url = reverse("inventory:remove_use", args=["dish", use.pk])
        self.assertEqual(self.client.get(url).status_code, 405)
        self.client.post(url)
        self.assertFalse(DishIngredient.objects.filter(pk=use.pk).exists())

    def test_recipe_page_lists_ingredients(self):
        DishIngredient.objects.create(dish=self.fries, ingredient=self.potato, quantity="150")
        r = self.client.get(reverse("inventory:dish_recipe", args=[self.fries.pk]))
        self.assertContains(r, "Potato")