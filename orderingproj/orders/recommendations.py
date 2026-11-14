"""Dish recommendation (M1, SF-12).

recommend_for(user) picks the main dish to show first on the menu:

- Customers with HISTORY_MIN_ORDERS or more orders: their most-ordered main
  from their own order history.
- Newer customers: the preferred-dish model trained in
  ml/notebooks/m1_preferred_dish.ipynb, using the age and employment status
  they gave at sign-up.

Guests and staff get no recommendation. The recommended dish must be a main
that is currently available; if the model can't be loaded, newer customers
simply get no recommendation and the menu works as normal.
"""
import logging
from collections import Counter
from pathlib import Path

from django.conf import settings

from menu.models import Dish

from .models import OrderItem

logger = logging.getLogger(__name__)

MODEL_PATH = Path(settings.BASE_DIR).parent / 'ml' / 'models' / 'm1_preferred_dish.joblib'
# Written by the staff "Retrain from real orders" button (orders/retrain.py).
# Not in git: each laptop's database has its own orders.
RETRAINED_PATH = MODEL_PATH.with_name('m1_preferred_dish_retrained.joblib')
HISTORY_MIN_ORDERS = 3

_bundle = None
_load_failed = False


def load_model():
    """Return the saved bundle {'model', 'features', ...}, or None if unavailable."""
    global _bundle, _load_failed
    if _bundle is None and not _load_failed:
        try:
            import joblib
            _bundle = joblib.load(active_path())
        except Exception:
            _load_failed = True
            logger.warning('Preferred-dish model could not be loaded from %s.', active_path())
    return _bundle


def active_path():
    """The retrained model if a manager has made one, otherwise the original."""
    return RETRAINED_PATH if RETRAINED_PATH.exists() else MODEL_PATH


def reload_model():
    """Forget the cached model so the next prediction loads the current file."""
    global _bundle, _load_failed
    _bundle, _load_failed = None, False


def build_features(age, employment_status, employment_values):
    """Same columns as the notebook: age plus one 0/1 column per employment status."""
    row = {'age': age}
    for status in employment_values:
        row[f'emp_{status}'] = int(employment_status == status)
    return row


def predict_from_profile(customer):
    """Dish name predicted from the customer's age and employment status, or None."""
    bundle = load_model()
    if bundle is None:
        return None
    try:
        import pandas as pd
        row = build_features(customer.age, customer.employment_status, bundle['employment_values'])
        return str(bundle['model'].predict(pd.DataFrame([row])[bundle['features']])[0])
    except Exception:
        logger.exception('Preferred-dish prediction failed.')
        return None


def counted_orders(customer):
    """The customer's orders that count as real orders (cancelled ones don't)."""
    return customer.orders.exclude(status='cancelled')


def favourite_from_history(customer, main_names):
    """The main the customer has ordered most (by quantity), or None.
    Ties go to the dish ordered most recently."""
    totals = Counter()
    latest = {}
    items = (OrderItem.objects
             .filter(order__in=counted_orders(customer), dish_name__in=main_names)
             .select_related('order'))
    for item in items:
        totals[item.dish_name] += item.quantity
        latest[item.dish_name] = max(latest.get(item.dish_name, item.order.placed_at), item.order.placed_at)
    if not totals:
        return None
    return max(totals, key=lambda name: (totals[name], latest[name]))


def recommend_for(user):
    """(dish, reason) for this user, or (None, None).
    reason is 'history' or 'profile'."""
    customer = getattr(user, 'customer', None) if user.is_authenticated else None
    if customer is None:
        return None, None

    mains = {dish.name: dish for dish in Dish.objects.filter(is_available=True, category=Dish.MAIN)
             .prefetch_related('option_groups__options') if not dish.sold_out}
    if not mains:
        return None, None

    if counted_orders(customer).count() >= HISTORY_MIN_ORDERS:
        name = favourite_from_history(customer, list(mains))
        if name in mains:
            return mains[name], 'history'

    name = predict_from_profile(customer)
    if name in mains:
        return mains[name], 'profile'
    return None, None
