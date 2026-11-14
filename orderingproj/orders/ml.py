"""Ready-time model (M3, SF-07).

Loads the model trained in ml/notebooks/m3_ready_time.ipynb and predicts how
many minutes an order will take to be ready. The model file is loaded once,
the first time it is needed, and kept in memory. If it can't be loaded (file
missing, packages not installed), predict_ready_minutes returns None and the
caller falls back to the simple rule in orders/views.py.
"""
import logging
from pathlib import Path

from django.conf import settings
from django.utils import timezone

logger = logging.getLogger(__name__)

MODEL_PATH = Path(settings.BASE_DIR).parent / 'ml' / 'models' / 'm3_ready_time.joblib'
# Written by the staff "Retrain from real orders" button (orders/retrain.py).
# Not in git: each laptop's database has its own orders.
RETRAINED_PATH = MODEL_PATH.with_name('m3_ready_time_retrained.joblib')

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
            logger.warning('Ready-time model could not be loaded from %s; using the fallback rule.', active_path())
    return _bundle


def active_path():
    """The retrained model if a manager has made one, otherwise the original."""
    return RETRAINED_PATH if RETRAINED_PATH.exists() else MODEL_PATH


def reload_model():
    """Forget the cached model so the next prediction loads the current file."""
    global _bundle, _load_failed
    _bundle, _load_failed = None, False


def is_peak(hour):
    """Same peak hours as the training notebook."""
    return 11 <= hour <= 13 or 18 <= hour <= 19


def build_features(prep_times, orders_in_queue, when=None):
    """The six features the model was trained on.

    prep_times: prep time in minutes of every item in the order, one entry per
    unit (so 2 burritos = [12, 12]).
    """
    local = timezone.localtime(when or timezone.now())   # Singapore time (settings.TIME_ZONE)
    return {
        'item_count': len(prep_times),
        'max_prep_time': max(prep_times),
        'total_prep_time': sum(prep_times),
        'orders_in_queue': orders_in_queue,
        'hour_of_day': local.hour,
        'is_weekend': int(local.weekday() >= 5),
    }


def predict_ready_minutes(prep_times, orders_in_queue, when=None):
    """Predicted minutes until the order is ready, or None if the model is unavailable."""
    bundle = load_model()
    if bundle is None or not prep_times:
        return None
    try:
        import pandas as pd
        row = pd.DataFrame([build_features(prep_times, orders_in_queue, when)])[bundle['features']]
        return float(bundle['model'].predict(row)[0])
    except Exception:
        logger.exception('Ready-time prediction failed; using the fallback rule.')
        return None
