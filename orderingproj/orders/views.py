import math
from datetime import datetime, timedelta
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Prefetch, Q
from django.template.defaultfilters import date as date_filter
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.http import Http404
from django.views.decorators.http import require_POST

from adminpanel.services import is_pickup_slot_available, next_opening
from inventory.services import deduct_stock, restore_stock
from menu.ml import suggest_addons
from menu.models import Dish

from . import ml
from .forms import GuestPhoneForm, ReviewForm, SupportRequestForm
from .recommendations import recommend_for
from .models import Order, OrderItem, OrderItemChoice, Review, SupportRequest

MAX_QUANTITY = 20
MAX_PORTIONS_PER_OPTION = 3    # e.g. at most 3 portions of chicken in one item

# Fallback rule, used only if the ready-time model (M3, orders/ml.py) can't be loaded.
MINUTES_PER_EXTRA_ITEM = 1
MINUTES_PER_ORDER_AHEAD = 2

# Pickup times (SF-07)
PICKUP_BUFFER_MINUTES = 5      # kitchen starts an order this long before (pickup time - time to make it)
PICKUP_SLOT_MINUTES = 15       # later pickup times are offered in 15-minute steps
PICKUP_SLOTS_OFFERED = 8       # up to 2 hours ahead

def find_dish(dish_id):
    """The menu dish with its option groups and options, or None if it doesn't exist."""
    return (Dish.objects.filter(pk=dish_id)
            .prefetch_related('option_groups__options').first())


def money(value):
    return f"{Decimal(value):.2f}"


def get_cart(request):
    """Return the cart from the session. Older cart items saved before
    quantities existed are treated as quantity 1. Carts saved before the
    menu moved to the database (no option portions) are cleared."""
    items = request.session.get('cart', [])
    if any('options' not in choice for item in items for choice in item.get('choices', [])):
        items = []
        request.session['cart'] = items
    for item in items:
        item.setdefault('quantity', 1)
    return items


def save_cart(request, items):
    request.session['cart'] = items


def cart_summary(items):
    """Add a line total to each item and work out the cart total.
    Items with quantity 0 are waiting to be removed, so they cost nothing."""
    total = Decimal('0')
    for item in items:
        line_total = Decimal(item['price']) * item['quantity']
        item['line_total'] = f"{line_total:.2f}"
        total += line_total
    return f"{total:.2f}"


def portions_label(options):
    """'Beans x2, Cheese' for display."""
    return ', '.join(o['name'] + (f" \u00d7{o['qty']}" if o['qty'] > 1 else '') for o in options)


def price_item(dish, selected):
    """Unit price of one item: base price, plus each option's extra price per
    portion, plus extra-portion charges for portions above a group's limit.

    selected: {group name: {option name: number of portions}}
    Returns (unit price, choices for the cart, list of extra-portion notes).

    When a group goes over its limit, the most expensive portions count as
    the included ones and the customer pays the extra-portion price of the
    cheapest portions beyond the limit.
    """
    unit = Decimal(dish.base_price)
    choices, notes = [], []
    for group in dish.option_groups.all():
        portions_by_option = selected.get(group.name, {})
        options = []
        portion_prices = []
        for option in group.options.all():
            qty = portions_by_option.get(option.name, 0)
            if qty:
                options.append({'name': option.name, 'qty': qty})
                unit += Decimal(option.extra_price) * qty
                portion_prices += [Decimal(option.extra_portion_price)] * qty
        over = len(portion_prices) - group.max_choices
        if over > 0:
            extra = sum(sorted(portion_prices)[:over])
            unit += extra
            notes.append(f"{group.name}: {over} extra portion{'s' if over > 1 else ''} (+${money(extra)})")
        if options:
            choices.append({'group': group.name, 'options': options, 'label': portions_label(options)})
    return unit, choices, notes


def build_groups(dish, selected):
    """The dish's option groups for the customise page, with the number of
    portions currently chosen for each option. Sold-out options stay in the
    list, flagged, so the page can grey them out."""
    groups = []
    for group in dish.option_groups.all():
        portions = selected.get(group.name, {})
        groups.append({
            'id': group.pk,
            'name': group.name,
            'min': group.min_choices,
            'max': group.max_choices,
            'cap': group.max_portions,
            'options': [{
                'id': option.pk,
                'name': option.name,
                'qty': portions.get(option.name, 0),
                'extra_price': option.extra_price,
                'extra_portion_price': option.extra_portion_price,
                'allow_extra': option.allow_extra_portions and not option.exclusive,
                'exclusive': option.exclusive,
                'sold_out': not option.is_available,
            } for option in group.options.all()],
            # Only mention extra portions when the group has an option that allows them.
            'has_extras': any(o.allow_extra_portions and not o.exclusive for o in group.options.all()),
        })
    return groups


def read_choices(request, dish):
    """Read the chosen portions from the customise form.

    Each option has a number box named 'opt-<option id>'. (A list of ticked
    option names under the group's name also counts, one portion each.)
    Returns (selected, error) where selected is {group: {option: portions}}.
    """
    selected = {}
    errors = []
    for group in dish.option_groups.all():
        ticked = request.POST.getlist(group.name)
        portions = {}
        for option in group.options.all():
            try:
                qty = int(request.POST.get(f'opt-{option.pk}') or 0)
            except ValueError:
                qty = 0
            qty += ticked.count(option.name)
            if qty <= 0:
                continue
            if not option.is_available:
                errors.append(f"{option.name} is sold out.")
                continue
            if qty > 1 and (not option.allow_extra_portions or option.exclusive):
                errors.append(f"{option.name} can only be ordered once.")
                qty = 1
            if qty > MAX_PORTIONS_PER_OPTION:
                errors.append(f"You can have at most {MAX_PORTIONS_PER_OPTION} portions of {option.name}.")
                qty = MAX_PORTIONS_PER_OPTION
            portions[option.name] = qty
        # An option that cannot be combined must be the only one chosen in its group.
        for option in group.options.all():
            if option.exclusive and option.name in portions and len(portions) > 1:
                errors.append(f"{option.name} can't be combined with other options.")
        # Options without extra portions cannot go past the group's limit.
        allowed = sum(q for o in group.options.all() if o.allow_extra_portions for q in [portions.get(o.name, 0)])
        if group.max_portions and sum(portions.values()) > group.max_portions:
            errors.append(f"Please choose at most {group.max_portions} portions for {group.name}.")
        elif sum(portions.values()) - group.max_choices > allowed:
            errors.append(f"Please choose at most {group.max_choices} for {group.name}.")
        if sum(portions.values()) < group.min_choices:
            errors.append(f"Please choose at least {group.min_choices} for {group.name}.")
        if portions:
            selected[group.name] = portions
    return selected, (' '.join(errors) or None)


def selected_from_choices(choices):
    """Cart choices -> {group: {option: portions}}."""
    return {c['group']: {o['name']: o['qty'] for o in c['options']} for c in choices}


def refresh_item(item):
    """Re-check a cart item against the current menu: update its price and
    mark it with a problem if the dish or any chosen option is no longer
    available. Returns the dish (or None)."""
    item.pop('problem', None)
    dish = find_dish(item['dish_id'])
    if dish is None or dish.sold_out:
        item['problem'] = f"{item['name']} is sold out."
        return None
    selected = selected_from_choices(item['choices'])
    available = {(g.name, o.name) for g in dish.option_groups.all() for o in g.options.all() if o.is_available}
    gone = [opt for group, opts in selected.items() for opt in opts if (group, opt) not in available]
    if gone:
        item['problem'] = f"{', '.join(gone)} {'is' if len(gone) == 1 else 'are'} sold out. Please edit this item."
    unit, choices, notes = price_item(dish, selected)
    item.update(price=money(unit), choices=choices, notes=notes)
    return dish


def menu(request):
    # Sold-out dishes stay on the menu, greyed out and not orderable, and go last.
    dishes = list(Dish.objects.prefetch_related('option_groups__options'))
    for dish in dishes:
        dish.is_sold_out = dish.sold_out
    # SF-12: the recommended main (from order history or the M1 model) goes first.
    recommended, reason = recommend_for(request.user)
    dishes.sort(key=lambda d: (d.is_sold_out, d.pk != (recommended.pk if recommended else None)))
    sections = [(label, [d for d in dishes if d.category == key]) for key, label in Dish.CATEGORY_CHOICES]
    return render(request, 'orders/orders.html', {
        'sections': [(label, items) for label, items in sections if items],
        'wait': current_wait_minutes(),
        'recommended': recommended,
        'recommended_reason': reason,
    })


def customise_page(request, dish, selected, error, notes=(), editing=False, quantity=None):
    unit = price_item(dish, selected)[0] if dish and not dish.sold_out else None
    return render(request, 'orders/customise.html', {
        'dish': dish,
        'groups': build_groups(dish, selected) if dish else [],
        'error': error,
        'unit_price': money(unit) if unit is not None else None,
        'max_portions': MAX_PORTIONS_PER_OPTION,
        'editing': editing,
        'quantity': quantity,
    })


def customise(request, dish_id):
    dish = find_dish(dish_id)
    error = None
    selected = {}

    if request.method == 'POST' and dish and not dish.sold_out:
        selected, error = read_choices(request, dish)
        if error is None:
            unit, choices, notes = price_item(dish, selected)
            items = get_cart(request)
            items.append({
                'dish_id': dish.pk,
                'name': dish.name,
                'price': money(unit),
                'choices': choices,
                'notes': notes,
                'quantity': 1,
            })
            save_cart(request, items)
            return redirect('cart')

    return customise_page(request, dish, selected, error)


def edit_cart_item(request, index):
    """Change the options of an item already in the cart (SF-04)."""
    items = get_cart(request)
    if not 0 <= index < len(items):
        return redirect('cart')
    item = items[index]
    dish = find_dish(item['dish_id'])
    if dish is None or dish.sold_out:
        return redirect('cart')

    error = None
    selected = selected_from_choices(item['choices'])

    if request.method == 'POST':
        selected, error = read_choices(request, dish)
        if error is None:
            unit, choices, notes = price_item(dish, selected)
            item.update(price=money(unit), choices=choices, notes=notes)
            item.pop('problem', None)
            save_cart(request, items)
            return redirect('cart')

    return customise_page(request, dish, selected, error, editing=True, quantity=item['quantity'])


@require_POST
def update_quantity(request, index):
    """The + and - buttons on the cart page. Going below 1 sets the
    quantity to 0, and the cart page then offers to remove the item."""
    items = get_cart(request)
    if 0 <= index < len(items):
        item = items[index]
        if request.POST.get('action') == 'increase':
            item['quantity'] = min(item['quantity'] + 1, MAX_QUANTITY)
        elif request.POST.get('action') == 'decrease':
            item['quantity'] = max(item['quantity'] - 1, 0)
        elif request.POST.get('action') == 'keep':
            item['quantity'] = max(item['quantity'], 1)
        save_cart(request, items)
    return redirect('cart')


@require_POST
def remove_cart_item(request, index):
    items = get_cart(request)
    if 0 <= index < len(items):
        items.pop(index)
        save_cart(request, items)
    return redirect('cart')


ADDON_LIMIT = 3


def addon_suggestions(items):
    """SF-13: up to 3 sides or drinks the customer is likely to want, from
    Davin's M2 association rules (menu.ml.suggest_addons). Nothing is
    suggested for an empty cart."""
    names = [item['name'] for item in items if item['quantity'] > 0]
    if not names:
        return []
    suggested = suggest_addons(names, limit=ADDON_LIMIT)
    dishes = {d.name: d for d in Dish.objects.filter(name__in=suggested, is_available=True)
              .prefetch_related('option_groups__options') if not d.sold_out}
    return [{
        'dish': dishes[name],
        # Add-ons with required choices go to the customise page instead.
        'needs_choices': any(g.min_choices > 0 for g in dishes[name].option_groups.all()),
    } for name in suggested if name in dishes]


@require_POST
def add_addon(request, dish_id):
    """One-click 'Add' for a suggested side or drink, then back to the page
    the customer was on (cart or checkout)."""
    back = request.POST.get('next', '')
    if not url_has_allowed_host_and_scheme(back, allowed_hosts={request.get_host()}):
        back = reverse('cart')
    dish = find_dish(dish_id)
    if dish is None or dish.sold_out:
        messages.error(request, 'Sorry, that item is sold out.')
        return redirect(back)
    if any(g.min_choices > 0 for g in dish.option_groups.all()):
        return redirect('customise', dish_id=dish.pk)

    items = get_cart(request)
    # Same plain item already in the cart: just add one more.
    for item in items:
        if item['dish_id'] == dish.pk and not item['choices']:
            item['quantity'] = min(item['quantity'] + 1, MAX_QUANTITY)
            break
    else:
        unit, choices, notes = price_item(dish, {})
        items.append({'dish_id': dish.pk, 'name': dish.name, 'price': money(unit),
                      'choices': choices, 'notes': notes, 'quantity': 1})
    save_cart(request, items)
    messages.success(request, f'Added {dish.name} to your order.')
    return redirect(back)


def cart(request):
    items = get_cart(request)
    for item in items:
        refresh_item(item)
    save_cart(request, items)
    total = cart_summary(items)
    has_problems = any(item.get('problem') and item['quantity'] > 0 for item in items)
    has_items_to_order = any(item['quantity'] > 0 for item in items) and not has_problems
    return render(request, 'orders/cart.html', {
        'items': items,
        'total': total,
        'max_quantity': MAX_QUANTITY,
        'has_items_to_order': has_items_to_order,
        'addons': addon_suggestions(items),
    })


def items_to_order(request):
    """Cart items with quantity above 0, re-checked against the current menu.
    Items set to 0 but not yet removed are left out of the order."""
    items = get_cart(request)
    for item in items:
        if item['quantity'] > 0:
            refresh_item(item)
    save_cart(request, items)
    return [item for item in items if item['quantity'] > 0]


def cart_has_problems(request, items):
    """If something in the cart has sold out, send the customer back to fix it."""
    problems = [item['problem'] for item in items if item.get('problem')]
    if problems:
        messages.error(request, 'Some items in your cart need changing before you can check out: ' + ' '.join(problems))
        return True
    return False


def prep_times_for(items):
    """Prep time in minutes of every unit in the order (2 burritos = [2, 2])."""
    prep = dict(Dish.objects.filter(pk__in=[item['dish_id'] for item in items])
                .values_list('pk', 'prep_time_minutes'))
    prep_times = []
    for item in items:
        prep_times += [prep.get(item['dish_id'], 1)] * item['quantity']
    return prep_times


def estimate_from_prep_times(prep_times):
    """Estimated minutes until ready, using the ready-time model (M3).

    If the model is unavailable, falls back to a simple rule: the slowest
    dish, plus a little for each extra item, plus time for the orders
    already in the queue.
    """
    # Only orders the kitchen should already be working on are ahead of this
    # one. An order booked for later (kitchen start still in the future)
    # does not delay it.
    orders_ahead = (Order.objects.filter(status__in=['received', 'preparing'])
                    .filter(Q(kitchen_start_at__isnull=True) | Q(kitchen_start_at__lte=timezone.now()))
                    .count())
    predicted = ml.predict_ready_minutes(prep_times, orders_ahead)
    if predicted is None:
        predicted = (max(prep_times)
                     + (len(prep_times) - 1) * MINUTES_PER_EXTRA_ITEM
                     + orders_ahead * MINUTES_PER_ORDER_AHEAD)

    # Whole minutes, rounded up, and never less than the slowest dish takes to make.
    return math.ceil(max(predicted, max(prep_times)))


def estimate_wait_minutes(items):
    """Estimated minutes until this order is ready (SF-07)."""
    return estimate_from_prep_times(prep_times_for(items))


def current_wait_minutes():
    """Live 'estimated wait right now' for the home and menu pages:
    one typical dish, given the orders currently in the queue."""
    mains = Dish.objects.filter(is_available=True, category=Dish.MAIN)
    typical_prep = max((d.prep_time_minutes for d in mains), default=2)
    return estimate_from_prep_times([typical_prep])


def make_minutes(items):
    """How long the kitchen needs to make every item in the order."""
    return sum(prep_times_for(items))


def pickup_slots(earliest):
    """Later pickup times the customer can choose: 15-minute steps after the
    earliest possible ready time, up to 2 hours ahead, inside opening hours (AD-13)."""
    local = timezone.localtime(earliest)
    minutes_past_hour = local.minute + local.second / 60
    first = (local.replace(minute=0, second=0, microsecond=0)
             + timedelta(minutes=math.floor(minutes_past_hour / PICKUP_SLOT_MINUTES + 1) * PICKUP_SLOT_MINUTES))
    slots = []
    for i in range(PICKUP_SLOTS_OFFERED):
        slot = first + timedelta(minutes=i * PICKUP_SLOT_MINUTES)
        if slot.date() != local.date():
            break
        if is_pickup_slot_available(slot):
            slots.append(slot)
    return slots


def closed_message(now):
    """'We're closed right now. We open tomorrow at 11:00 a.m.' for the checkout page."""
    opens = next_opening(now)
    if opens is None:
        return "We're closed right now."
    days_away = (opens.date() - timezone.localtime(now).date()).days
    when = {0: '', 1: ' tomorrow'}.get(days_away, f' on {date_filter(opens, "l")}')
    return f"We're closed right now. We open{when} at {date_filter(opens, 'g:i a')}."


def slot_value(slot):
    return timezone.localtime(slot).strftime('%Y-%m-%dT%H:%M')


def kitchen_start_time(pickup_time, items, placed_at):
    """When the kitchen should start the order: 5 minutes plus the time to
    make the items before pickup, but never before the order was placed."""
    start = pickup_time - timedelta(minutes=PICKUP_BUFFER_MINUTES + make_minutes(items))
    return max(start, placed_at)


def guest_start(request):
    """'Order as guest': ask for a mobile number before ordering, so the
    order can be traced to the person who placed it (SF-06)."""
    if request.user.is_authenticated:
        return redirect('menu')

    next_url = request.POST.get('next') or request.GET.get('next') or ''
    if not url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}):
        next_url = ''

    if request.method == 'POST':
        form = GuestPhoneForm(request.POST)
        if form.is_valid():
            request.session['guest_phone'] = form.cleaned_data['phone']
            return redirect(next_url or 'menu')
    else:
        form = GuestPhoneForm(initial={'phone': request.session.get('guest_phone', '')})

    return render(request, 'orders/guest.html', {'form': form, 'next': next_url})


def needs_identity(request):
    """True if nobody is logged in and no guest phone number has been given."""
    return not request.user.is_authenticated and not request.session.get('guest_phone')


def ask_for_identity(request):
    return redirect(f"{reverse('guest_start')}?next={reverse('checkout')}")


def checkout(request):
    """Step 1: review the order, see the estimated ready time and choose a
    pickup time (SF-07)."""
    items = items_to_order(request)
    if not items or cart_has_problems(request, items):
        return redirect('cart')
    if needs_identity(request):
        return ask_for_identity(request)
    total = cart_summary(items)

    now = timezone.now()
    wait = estimate_wait_minutes(items)
    earliest = now + timedelta(minutes=wait)
    if not is_pickup_slot_available(earliest):
        return render(request, 'orders/checkout.html', {
            'items': items, 'total': total, 'closed': True, 'closed_message': closed_message(now),
        })
    slots = pickup_slots(earliest)
    error = None

    if request.method == 'POST':
        choice = request.POST.get('pickup', 'asap')
        if choice == 'asap' or choice in [slot_value(slot) for slot in slots]:
            request.session['pickup_choice'] = choice
            return redirect('payment')
        error = 'That pickup time is no longer available. Please choose again.'

    return render(request, 'orders/checkout.html', {
        'items': items,
        'total': total,
        'wait': wait,
        'earliest': earliest,
        'slots': [{'value': slot_value(slot), 'time': slot} for slot in slots],
        'selected': request.session.get('pickup_choice', 'asap'),
        'error': error,
        'addons': addon_suggestions(items),
    })


def chosen_pickup(request, earliest):
    """The pickup time chosen at checkout: (time, is_asap).
    A chosen time that is now earlier than the order can be ready becomes ASAP."""
    choice = request.session.get('pickup_choice', 'asap')
    if choice != 'asap':
        try:
            naive = datetime.strptime(choice, '%Y-%m-%dT%H:%M')
            chosen = timezone.make_aware(naive)
            if chosen >= earliest:
                return chosen, False
        except ValueError:
            pass
    return earliest, True


def payment(request):
    """Step 2: pay (simulated). Paying saves the order and empties the cart."""
    items = items_to_order(request)
    if not items or cart_has_problems(request, items):
        return redirect('cart')
    if needs_identity(request):
        return ask_for_identity(request)
    total = cart_summary(items)

    now = timezone.now()
    wait = estimate_wait_minutes(items)
    pickup_time, pickup_asap = chosen_pickup(request, now + timedelta(minutes=wait))
    if not is_pickup_slot_available(pickup_time):
        return redirect('checkout')       # the shop is closed at that time (AD-13)

    if request.method == 'POST':
        # No real payment is taken: pressing Pay always succeeds.
        customer = getattr(request.user, 'customer', None) if request.user.is_authenticated else None
        with transaction.atomic():
            order = Order.objects.create(
                customer=customer,
                guest_contact='' if customer else request.session.get('guest_phone', ''),
                total=Decimal(total),
                estimated_wait_minutes=wait,
                pickup_time=pickup_time,
                pickup_asap=pickup_asap,
                kitchen_start_at=kitchen_start_time(pickup_time, items, now),
            )
            for item in items:
                order_item = OrderItem.objects.create(
                    order=order,
                    dish_id=item['dish_id'],
                    dish_name=item['name'],
                    price_at_order=Decimal(item['price']),   # includes option and extra-portion charges
                    quantity=item['quantity'],
                )
                for choice in item['choices']:
                    for option in choice['options']:
                        OrderItemChoice.objects.create(
                            item=order_item, group_name=choice['group'],
                            option_name=option['name'], quantity=option['qty'])
            # Use up the ingredients in Davin's inventory (shown in the admin
            # panel's Inventory page). Inside the same transaction, so an order
            # is never saved without its stock being taken off.
            deduct_stock(order)

        save_cart(request, [])
        request.session.pop('pickup_choice', None)
        # Remember which orders this browser placed, so guests can see their confirmation.
        request.session['my_orders'] = request.session.get('my_orders', []) + [order.pk]
        # Redirect so that refreshing the confirmation page cannot place the order twice.
        return redirect('order_confirmation', order_id=order.pk)

    return render(request, 'orders/payment.html', {
        'items': items,
        'total': total,
        'pickup_time': pickup_time,
        'pickup_asap': pickup_asap,
        'wait': wait,
    })


def can_view_order(request, order):
    """Only the browser that placed the order, or the logged-in customer who
    owns it, may see its confirmation and tracking pages."""
    placed_here = order.pk in request.session.get('my_orders', [])
    own_order = (order.customer is not None
                 and request.user.is_authenticated
                 and order.customer.user_id == request.user.pk)
    return placed_here or own_order


def order_confirmation(request, order_id):
    """Step 3: show the order number and estimated wait."""
    order = get_object_or_404(Order, pk=order_id)
    if not can_view_order(request, order):
        return redirect('menu')
    return render(request, 'orders/confirmation.html', {'order': order})


TRACKING_REFRESH_SECONDS = 30
TRACKING_STEPS = [
    ('received', 'Received'),
    ('preparing', 'Being prepared'),
    ('ready', 'Ready for pickup'),
    ('collected', 'Collected'),
]


def order_tracking(request, order_id):
    """SF-10: live order status. Staff move the order along in the order
    queue (admin panel); this page reloads itself every 30 seconds to show
    the latest status until the order is collected or cancelled."""
    order = get_object_or_404(
        Order.objects.prefetch_related(Prefetch('items', queryset=OrderItem.objects.prefetch_related('choices'))),
        pk=order_id,
    )
    if not can_view_order(request, order):
        return redirect('menu')

    keys = [key for key, _ in TRACKING_STEPS]
    current = keys.index(order.status) if order.status in keys else -1
    steps = [{
        'label': label,
        'state': 'done' if i < current else 'current' if i == current else 'upcoming',
    } for i, (key, label) in enumerate(TRACKING_STEPS)]

    minutes_left = None
    if order.status in ('received', 'preparing') and order.pickup_time:
        minutes_left = max(0, math.ceil((order.pickup_time - timezone.now()).total_seconds() / 60))

    return render(request, 'orders/order_tracking.html', {
        'order': order,
        'steps': steps,
        'minutes_left': minutes_left,
        'active': order.status in Order.CURRENT_STATUSES,
        'refresh_seconds': TRACKING_REFRESH_SECONDS,
        'checked_at': timezone.now(),
    })



def cancel_order(request, order_id):
    """SF-17: cancel an order placed by mistake, before the kitchen starts it.
    GET shows a confirmation page; POST cancels, refunds (simulated) and puts
    the ingredients back in stock."""
    order = get_object_or_404(Order.objects.prefetch_related('items'), pk=order_id)
    if not can_view_order(request, order):
        return redirect('menu')
    if not order.can_cancel:
        messages.error(request, 'This order can no longer be cancelled because the kitchen has already started it.')
        return redirect('order_tracking', order_id=order.pk)

    if request.method == 'POST':
        with transaction.atomic():
            # Only cancel if it is still 'received' at this exact moment, in case
            # staff pressed "Start preparing" while the customer was on this page.
            changed = Order.objects.filter(pk=order.pk, status='received').update(
                status='cancelled', payment_status='refunded')
            if changed:
                restore_stock(order)
        if not changed:
            messages.error(request, 'Sorry, the kitchen has just started your order, so it can no longer be cancelled.')
            return redirect('order_tracking', order_id=order.pk)
        messages.success(request, f'Order #{order.order_number} has been cancelled. '
                                  f'${order.total} will be refunded to your original payment method.')
        return redirect('order_tracking', order_id=order.pk)

    return render(request, 'orders/cancel_order.html', {'order': order})


def review_order(request, order_id):
    """SF-14: rate a collected order from 1 to 5 stars and leave a comment.
    Only available once the order has been collected, and only once per order."""
    order = get_object_or_404(Order, pk=order_id)
    if not can_view_order(request, order):
        return redirect('menu')
    if order.status != 'collected':
        messages.info(request, 'You can review your order once you have collected it.')
        return redirect('order_tracking', order_id=order.pk)

    existing = Review.objects.filter(order=order).first()
    if existing is None and request.method == 'POST':
        form = ReviewForm(request.POST)
        if form.is_valid():
            Review.objects.create(order=order, rating=form.cleaned_data['rating'],
                                  comment=form.cleaned_data['comment'].strip())
            messages.success(request, 'Thank you for your review!')
            return redirect('review_order', order_id=order.pk)
    else:
        form = ReviewForm()

    return render(request, 'orders/review.html', {'order': order, 'review': existing, 'form': form})



def support_requests(request, order_id):
    """SF-15: the support requests raised on an order, with their status
    (pending / resolved) and any reply from staff."""
    order = get_object_or_404(Order, pk=order_id)
    if not can_view_order(request, order):
        return redirect('menu')
    return render(request, 'orders/support_requests.html', {
        'order': order,
        'requests': order.support_requests.select_related('item'),
    })


def report_problem(request, order_id):
    """SF-15: report a problem with a collected order: category (missing item,
    wrong item, quality problem or other with a short description), the item
    it is about, and what went wrong."""
    order = get_object_or_404(Order.objects.prefetch_related('items'), pk=order_id)
    if not can_view_order(request, order):
        return redirect('menu')
    if order.status != 'collected':
        messages.info(request, 'You can report a problem once you have collected your order.')
        return redirect('order_tracking', order_id=order.pk)

    if request.method == 'POST':
        form = SupportRequestForm(request.POST, order=order)
        if form.is_valid():
            category = form.cleaned_data['category']
            SupportRequest.objects.create(
                order=order,
                item=form.selected_item(),
                category=category,
                other_detail=form.cleaned_data['other_detail'].strip() if category == SupportRequest.OTHER else '',
                description=form.cleaned_data['description'].strip(),
            )
            messages.success(request, "Thanks for letting us know. We'll look into it and reply here.")
            return redirect('support_requests', order_id=order.pk)
    else:
        form = SupportRequestForm(order=order)

    return render(request, 'orders/report_problem.html', {'order': order, 'form': form})


HISTORY_LIMIT = 10


def customer_orders(request):
    """Orders placed by the logged-in customer, newest first."""
    customer = getattr(request.user, 'customer', None)
    if customer is None:
        return Order.objects.none()
    return customer.orders.order_by('-placed_at', '-pk')


@login_required
def order_history(request):
    """The customer's 10 most recent orders (SF-11)."""
    orders = customer_orders(request).prefetch_related(
        Prefetch('items', queryset=OrderItem.objects.prefetch_related('choices')),
    )[:HISTORY_LIMIT]
    return render(request, 'orders/order_history.html', {'orders': orders})


@login_required
@require_POST
def reorder(request, order_id):
    """'Order again': copy every item of a past order into the cart,
    using today's menu prices. Dishes or options no longer on the menu
    are skipped."""
    order = customer_orders(request).filter(pk=order_id).first()
    if order is None:
        raise Http404('Order not found')

    items = get_cart(request)
    added = 0
    skipped = False
    for past_item in order.items.prefetch_related('choices'):
        dish = find_dish(past_item.dish_id)
        if dish is None or dish.sold_out:
            skipped = True
            continue
        available = {(g.name, o.name) for g in dish.option_groups.all() for o in g.options.all() if o.is_available}
        selected = {}
        for choice in past_item.choices.all():
            if (choice.group_name, choice.option_name) in available:
                selected.setdefault(choice.group_name, {})[choice.option_name] = choice.quantity
            else:
                skipped = True
        unit, choices, notes = price_item(dish, selected)
        items.append({
            'dish_id': dish.pk,
            'name': dish.name,
            'price': money(unit),
            'choices': choices,
            'notes': notes,
            'quantity': min(past_item.quantity, MAX_QUANTITY),
        })
        added += past_item.quantity
    save_cart(request, items)

    messages.success(request, f'Added {added} item{"s" if added != 1 else ""} from order #{order.order_number} to your cart.')
    if skipped:
        messages.warning(request, 'Some dishes or options are no longer on the menu, so they were left out.')
    return redirect('cart')
