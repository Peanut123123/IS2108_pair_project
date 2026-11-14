"""Retrain M3 and M1 from the shop's own orders (manager-only "Models" page).

The original models were trained in the notebooks on synthetic data. Once the
shop has real orders, a manager can retrain each model from the database:

- M3 (ready time): every completed "as soon as possible" order, with the same
  six features the notebook uses and the real minutes it took to be ready.
- M1 (preferred dish): every main ordered by a logged-in customer, with that
  customer's age and employment status, limited to today's menu.

The same scikit-learn models as in the notebooks are trained, and the result
is saved next to the original file as *_retrained.joblib. The app then uses
the retrained file; deleting it ("Go back to the original model") switches
back. Cancelled orders are never used.
"""
from datetime import datetime, timezone as dt_timezone

import joblib
import pandas as pd
from sklearn.ensemble import RandomForestRegressor
from sklearn.metrics import accuracy_score, mean_absolute_error
from sklearn.model_selection import train_test_split
from sklearn.tree import DecisionTreeClassifier

from accounts.models import Customer
from menu.models import Dish

from . import ml, recommendations
from .models import Order, OrderItem

MIN_ROWS = 30          # fewer than this and a model would mostly learn noise
TEST_SHARE = 0.2       # same 80/20 split as the notebooks


# ---------------------------------------------------------------- M3 data

def queue_when_placed(order, others):
    """How many orders were waiting (placed earlier, not yet ready) when this
    order was placed: the same 'orders_in_queue' the app uses at payment."""
    return sum(
        1 for other in others
        if other.placed_at < order.placed_at
        and (other.actual_ready_at is None or other.actual_ready_at > order.placed_at)
    )


def m3_training_rows():
    """One row per completed ASAP order: the six M3 features plus the real ready time."""
    prep = dict(Dish.objects.values_list('pk', 'prep_time_minutes'))
    orders = list(Order.objects.exclude(status='cancelled').prefetch_related('items'))
    rows = []
    for order in orders:
        if not order.pickup_asap or order.actual_ready_at is None:
            continue
        prep_times = []
        for item in order.items.all():
            if item.dish_id not in prep:          # dish deleted since: can't rebuild the features
                prep_times = []
                break
            prep_times += [prep[item.dish_id]] * item.quantity
        if not prep_times:
            continue
        row = ml.build_features(prep_times, queue_when_placed(order, orders), order.placed_at)
        row['ready_minutes'] = order.actual_ready_minutes
        rows.append(row)
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- M1 data

def m1_training_rows():
    """One row per main ordered by a logged-in customer, for mains on today's menu."""
    mains = set(Dish.objects.filter(category=Dish.MAIN).values_list('name', flat=True))
    items = (OrderItem.objects
             .filter(order__customer__isnull=False, dish_name__in=mains)
             .exclude(order__status='cancelled')
             .select_related('order__customer'))
    return pd.DataFrame([{
        'age': item.order.customer.age,
        'employment_status': item.order.customer.employment_status,
        'preferred_dish': item.dish_name,
    } for item in items])


def m1_features(df, employment_values):
    """Same columns as the M1 notebook: age plus one 0/1 column per employment status."""
    X = pd.DataFrame({'age': df['age']})
    for status in employment_values:
        X[f'emp_{status}'] = (df['employment_status'] == status).astype(int)
    return X


# ---------------------------------------------------------------- status for the page

def model_status(module):
    """What the app is using now, for the Models page."""
    retrained = module.RETRAINED_PATH.exists()
    bundle = module.load_model()
    return {
        'retrained': retrained,
        'bundle': bundle or {},
    }


def usable_rows():
    return {'m3': len(m3_training_rows()), 'm1': len(m1_training_rows())}


# ---------------------------------------------------------------- retraining

def retrain_m3():
    """Train M3 on real orders. Returns (ok, message)."""
    df = m3_training_rows()
    if len(df) < MIN_ROWS:
        return False, f'Not enough completed orders yet: {len(df)} of {MIN_ROWS} needed.'

    features = list(ml.build_features([1], 0).keys())
    X, y = df[features], df['ready_minutes']
    X_train, X_test, y_train, y_test = train_test_split(X, y, test_size=TEST_SHARE, random_state=42)

    model = RandomForestRegressor(n_estimators=100, max_depth=8, random_state=42)
    model.fit(X_train, y_train)
    mae = mean_absolute_error(y_test, model.predict(X_test))

    joblib.dump({
        'model': model,
        'features': features,
        'model_name': 'Random forest',
        'test_mae_minutes': round(float(mae), 2),
        'trained_on': f'{len(df)} real orders',
        'trained_at': datetime.now(dt_timezone.utc),
    }, ml.RETRAINED_PATH, compress=3)
    ml.reload_model()
    return True, f'Ready-time model retrained on {len(df)} real orders (test error {mae:.1f} min).'


def retrain_m1():
    """Train M1 on real orders. Returns (ok, message)."""
    df = m1_training_rows()
    if len(df) < MIN_ROWS:
        return False, f'Not enough ordered mains from customers yet: {len(df)} of {MIN_ROWS} needed.'
    dishes = sorted(df['preferred_dish'].unique())
    if len(dishes) < 2:
        return False, 'Customers have only ordered one main so far, so there is nothing to learn yet.'

    employment_values = [value for value, _ in Customer.EMPLOYMENT_CHOICES]
    X, y = m1_features(df, employment_values), df['preferred_dish']
    X_train, X_test, y_train, y_test = train_test_split(X, y, test_size=TEST_SHARE, random_state=42)

    model = DecisionTreeClassifier(max_depth=4, random_state=42)
    model.fit(X_train, y_train)
    accuracy = accuracy_score(y_test, model.predict(X_test))

    joblib.dump({
        'model': model,
        'features': list(X.columns),
        'employment_values': employment_values,
        'dishes': dishes,
        'model_name': 'Decision tree',
        'test_accuracy': round(float(accuracy), 3),
        'trained_on': f'{len(df)} ordered mains',
        'trained_at': datetime.now(dt_timezone.utc),
    }, recommendations.RETRAINED_PATH, compress=3)
    recommendations.reload_model()
    return True, f'Recommendation model retrained on {len(df)} ordered mains (test accuracy {accuracy:.0%}).'


def reset_to_original(module):
    """Delete the retrained file so the app goes back to the notebook model."""
    if module.RETRAINED_PATH.exists():
        module.RETRAINED_PATH.unlink()
    module.reload_model()
