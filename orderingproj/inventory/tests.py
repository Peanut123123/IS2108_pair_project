from decimal import Decimal

from django.test import TestCase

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