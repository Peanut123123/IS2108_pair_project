from collections import defaultdict
from decimal import Decimal

from django.db import transaction
from django.db.models import F

from menu.models import Dish, Option
from .models import DishIngredient, Ingredient, OptionIngredient, StockMovement


def _ingredients_needed(order):
    """{ingredient_id: quantity} that this order uses. Empty if no recipes are recorded."""
    needed = defaultdict(Decimal)
    for item in order.items.prefetch_related('choices'):
        for use in DishIngredient.objects.filter(dish_id=item.dish_id):
            needed[use.ingredient_id] += use.quantity * item.quantity
        for choice in item.choices.all():
            portions = getattr(choice, 'quantity', 1)   # OrderItemChoice.quantity arrives with orders 0004
            uses = OptionIngredient.objects.filter(
                option__group__dish_id=item.dish_id,
                option__group__name=choice.group_name,
                option__name=choice.option_name,
            )
            for use in uses:
                needed[use.ingredient_id] += use.quantity * portions * item.quantity
    return needed


def _mark_sold_out_if_empty(ingredient_ids):
    """Mark dishes and options that use an empty ingredient as sold out (AD-04)."""
    empty = list(
        Ingredient.objects.filter(pk__in=ingredient_ids, stock_quantity__lte=0)
        .values_list('pk', flat=True)
    )
    if empty:
        Option.objects.filter(ingredient_uses__ingredient_id__in=empty).update(is_available=False)
        Dish.objects.filter(ingredient_uses__ingredient_id__in=empty).update(is_available=False)


@transaction.atomic
def deduct_stock(order):
    """Use up the ingredients of an accepted order. Safe to call twice, and a no-op if nothing is recorded."""
    if StockMovement.objects.filter(order_id=order.pk, reason=StockMovement.ORDER).exists():
        return
    needed = _ingredients_needed(order)
    for ingredient_id, quantity in needed.items():
        Ingredient.objects.filter(pk=ingredient_id).update(stock_quantity=F('stock_quantity') - quantity)
        StockMovement.objects.create(
            ingredient_id=ingredient_id, change=-quantity,
            reason=StockMovement.ORDER, order_id=order.pk,
        )
    _mark_sold_out_if_empty(needed.keys())


@transaction.atomic
def restore_stock(order):
    """Give back what deduct_stock used for this order, once. A no-op if nothing was deducted."""
    movements = StockMovement.objects.filter(order_id=order.pk)
    if movements.filter(reason=StockMovement.RESTORE).exists():
        return
    for movement in movements.filter(reason=StockMovement.ORDER):
        give_back = -movement.change
        Ingredient.objects.filter(pk=movement.ingredient_id).update(
            stock_quantity=F('stock_quantity') + give_back
        )
        StockMovement.objects.create(
            ingredient_id=movement.ingredient_id, change=give_back,
            reason=StockMovement.RESTORE, order_id=order.pk,
        )

@transaction.atomic
def restock(ingredient, quantity):
    """Add stock and record it in the ledger."""
    Ingredient.objects.filter(pk=ingredient.pk).update(
        stock_quantity=F('stock_quantity') + quantity
    )
    StockMovement.objects.create(
        ingredient=ingredient, change=quantity, reason=StockMovement.RESTOCK,
    )