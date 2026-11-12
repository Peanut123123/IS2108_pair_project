"""Add-on suggestions (M2, SF-13).

Uses the association rules mined in ml/notebooks/m2_addon_rules.ipynb to suggest
sides and drinks for a cart. The rules file is loaded once and kept in memory.
If it can't be loaded or no rule matches, we fall back to the best-selling
sides and drinks. suggest_addons never raises.
"""
import logging
from pathlib import Path

from django.conf import settings
from django.db.models import Sum

from orders.models import OrderItem
from .models import Dish

logger = logging.getLogger(__name__)

RULES_PATH = Path(settings.BASE_DIR).parent / 'ml' / 'models' / 'm2_addon_rules.joblib'

_rules = None
_load_failed = False


def load_rules():
    """Return the saved list of rules, or None if the file can't be loaded."""
    global _rules, _load_failed
    if _rules is None and not _load_failed:
        try:
            import joblib
            _rules = joblib.load(RULES_PATH)
        except Exception:
            _load_failed = True
            logger.warning('Add-on rules could not be loaded from %s; using best sellers.', RULES_PATH)
    return _rules


def _from_rules(cart, candidates, limit):
    """Add-ons from rules whose antecedent items are all in the cart, best lift first."""
    rules = load_rules()
    if not rules:
        return []
    best = {}                                    # add-on name -> (lift, confidence)
    for rule in rules:
        name = rule['consequent']
        if name not in candidates:
            continue
        if not set(rule['antecedents']) <= cart:
            continue
        score = (rule['lift'], rule['confidence'])
        if name not in best or score > best[name]:
            best[name] = score
    ranked = sorted(best, key=lambda n: best[n], reverse=True)
    return ranked[:limit]


def _best_sellers(candidates, limit):
    """Best-selling add-ons by units ordered (cancelled orders excluded)."""
    rows = (
        OrderItem.objects.filter(dish_name__in=candidates)
        .exclude(order__status='cancelled')
        .values('dish_name')
        .annotate(total=Sum('quantity'))
        .order_by('-total', 'dish_name')
    )
    names = [row['dish_name'] for row in rows][:limit]
    for name in sorted(candidates):              # add-ons never ordered yet still qualify
        if len(names) >= limit:
            break
        if name not in names:
            names.append(name)
    return names


def suggest_addons(cart_dish_names, limit=3):
    """Up to `limit` side/drink names to suggest for the cart. Never raises."""
    try:
        cart = set(cart_dish_names)
        available = set(
            Dish.objects.filter(category__in=[Dish.SIDE, Dish.DRINK], is_available=True)
            .values_list('name', flat=True)
        )
        candidates = available - cart
        if limit <= 0 or not candidates:
            return []
        return _from_rules(cart, candidates, limit) or _best_sellers(candidates, limit)
    except Exception:
        logger.exception('Add-on suggestion failed.')
        return []