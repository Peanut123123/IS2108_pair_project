import json
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.core.management.color import no_style
from django.db import connection, transaction
from django.utils import timezone

from .models import DEFAULT_CLOSE, DEFAULT_OPEN, OpeningHours


def is_pickup_slot_available(slot_datetime):
    """True if the shop is open at this pickup time (AD-13).

    The closing time itself is allowed: with hours of 11:00-21:00, a 21:00 pickup is fine.
    A weekday with no saved hours uses the defaults (11:00-21:00).
    """
    if timezone.is_naive(slot_datetime):
        slot_datetime = timezone.make_aware(slot_datetime)
    local = timezone.localtime(slot_datetime)
    hours = OpeningHours.objects.filter(weekday=local.weekday()).first()
    if hours is None:
        return DEFAULT_OPEN <= local.time() <= DEFAULT_CLOSE
    if hours.is_closed:
        return False
    return hours.open_time <= local.time() <= hours.close_time


def next_opening(moment):
    """The next time the shop opens after this moment (an aware datetime), or None if
    it never opens in the coming week. A weekday with no saved hours uses the defaults."""
    local = timezone.localtime(moment)
    for offset in range(8):
        day = local.date() + timedelta(days=offset)
        hours = OpeningHours.objects.filter(weekday=day.weekday()).first()
        if hours is None:
            opens, closed = DEFAULT_OPEN, False
        else:
            opens, closed = hours.open_time, hours.is_closed
        if closed:
            continue
        start = timezone.make_aware(datetime.combine(day, opens))
        if start > local:
            return start
    return None


# The starting stock comes from the demo data export.
DEMO_DATA_PATH = Path(settings.BASE_DIR) / 'menu' / 'fixtures' / 'demo_data.json'


class ResetError(Exception):
    """The reset could not start; nothing was changed."""


def reset_orders_and_stock():
    """Delete every order and put stock back to its starting state.

    Deleting orders also deletes their items, reviews and support requests, and the next order is numbered #001 again. The stock log is
    rebuilt from the first restock entries in the demo data, and each ingredient's stock is the
    total of those entries, so stock and log always agree. An ingredient that is not in the demo
    data goes back to 0. The menu, recipes, opening hours and accounts are not touched.
    Returns {'orders': how many orders were deleted, 'ingredients': how many ingredients were reset}.
    """
    from inventory.models import Ingredient, StockMovement
    from orders.models import Order, OrderItem, OrderItemChoice, Review, SupportRequest

    try:
        rows = json.loads(Path(DEMO_DATA_PATH).read_text(encoding='utf-8'))
        starts = [r['fields'] for r in rows
                  if r['model'] == 'inventory.stockmovement' and r['fields']['reason'] in ('restock', 'adjust')]
    except (OSError, ValueError, KeyError, TypeError):
        raise ResetError('The starting stock file (menu/fixtures/demo_data.json) could not be read. Nothing was changed.')

    with transaction.atomic():
        orders = Order.objects.count()
        Order.objects.all().delete()
        StockMovement.objects.all().delete()
        # Deleting rows does not restart the id counter, and the order number comes from the id,
        # so restart the counters too: the next order is #001 again.
        tables = [{'table': m._meta.db_table, 'column': m._meta.pk.column}
                  for m in (Order, OrderItem, OrderItemChoice, Review, SupportRequest, StockMovement)]
        with connection.cursor() as cursor:
            for statement in connection.ops.sequence_reset_by_name_sql(no_style(), tables):
                cursor.execute(statement)
        Ingredient.objects.update(stock_quantity=0)
        known = set(Ingredient.objects.values_list('pk', flat=True))
        for fields in starts:
            if fields['ingredient'] not in known:
                continue
            change = Decimal(str(fields['change']))
            StockMovement.objects.create(ingredient_id=fields['ingredient'], change=change, reason=fields['reason'])
            ingredient = Ingredient.objects.get(pk=fields['ingredient'])
            ingredient.stock_quantity += change
            ingredient.save(update_fields=['stock_quantity'])
    return {'orders': orders, 'ingredients': len(known)}
