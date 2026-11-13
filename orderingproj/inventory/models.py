from decimal import Decimal

from django.core.validators import MinValueValidator
from django.db import models

from menu.models import Dish, Option


class Ingredient(models.Model):
    name = models.CharField(max_length=50, unique=True)
    unit = models.CharField(max_length=10, default='pcs', help_text='e.g. g, ml, pcs')
    stock_quantity = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    low_stock_threshold = models.DecimalField(
        max_digits=10, decimal_places=2, default=0, validators=[MinValueValidator(0)],
    )

    class Meta:
        ordering = ['name']

    @property
    def is_low(self):
        return self.stock_quantity <= self.low_stock_threshold

    def __str__(self):
        return self.name


class DishIngredient(models.Model):
    """Ingredient used by one unit of a dish, e.g. one Fries uses 150 g of potato."""
    dish = models.ForeignKey(Dish, related_name='ingredient_uses', on_delete=models.CASCADE)
    ingredient = models.ForeignKey(Ingredient, related_name='dish_uses', on_delete=models.CASCADE)
    quantity = models.DecimalField(
        max_digits=8, decimal_places=2, validators=[MinValueValidator(Decimal('0.01'))],
    )

    class Meta:
        unique_together = ('dish', 'ingredient')


class OptionIngredient(models.Model):
    """Ingredient used by one portion of an option, e.g. one Chicken portion uses 100 g."""
    option = models.ForeignKey(Option, related_name='ingredient_uses', on_delete=models.CASCADE)
    ingredient = models.ForeignKey(Ingredient, related_name='option_uses', on_delete=models.CASCADE)
    quantity = models.DecimalField(
        max_digits=8, decimal_places=2, validators=[MinValueValidator(Decimal('0.01'))],
    )

    class Meta:
        unique_together = ('option', 'ingredient')


class StockMovement(models.Model):
    """Every change to an ingredient's stock. Negative change = stock used."""
    ORDER = 'order'
    RESTORE = 'restore'
    RESTOCK = 'restock'
    ADJUST = 'adjust'
    REASON_CHOICES = [
        (ORDER, 'Used by an order'),
        (RESTORE, 'Returned from a cancelled order'),
        (RESTOCK, 'Restock'),
        (ADJUST, 'Manual adjustment'),
    ]

    ingredient = models.ForeignKey(Ingredient, related_name='movements', on_delete=models.CASCADE)
    change = models.DecimalField(max_digits=10, decimal_places=2)
    reason = models.CharField(max_length=10, choices=REASON_CHOICES)
    # A plain id, like OrderItem.dish_id: inventory does not depend on the orders app.
    order_id = models.PositiveIntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at', '-id']