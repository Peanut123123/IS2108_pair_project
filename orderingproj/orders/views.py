import math
from datetime import datetime, timedelta
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Prefetch
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.http import Http404
from django.views.decorators.http import require_POST

from . import ml
from .forms import GuestPhoneForm
from .models import Order, OrderItem, OrderItemChoice

MAX_QUANTITY = 20

# Fallback rule, used only if the ready-time model (M3, orders/ml.py) can't be loaded.
MINUTES_PER_EXTRA_ITEM = 1
MINUTES_PER_ORDER_AHEAD = 2

# Pickup times (SF-07)
PICKUP_BUFFER_MINUTES = 5      # kitchen starts an order this long before (pickup time - time to make it)
PICKUP_SLOT_MINUTES = 15       # later pickup times are offered in 15-minute steps
PICKUP_SLOTS_OFFERED = 8       # up to 2 hours ahead
LAST_PICKUP_HOUR = 22          # no pickup times at or after 10pm (until opening hours exist, AD-13)

DISHES = [
    {
        'id': 1, 'name': 'Burrito', 'price': '8.50', 'prep_time': 2,
        'groups': [
            {'name': 'Wrap', 'max': 1, 'options': ['Flour', 'Wholewheat']},
            {'name': 'Protein', 'max': 1, 'options': ['Chicken', 'Beef', 'Lamb']},
            {'name': 'Fillings', 'max': 3, 'options': ['Beans', 'Cheese', 'Salsa', 'Guacamole']},
            {'name': 'Sauce', 'max': 2, 'options': ['Garlic', 'Chilli', 'Tahini']}
        ],
    },
    {
        'id': 2, 'name': 'Kebab', 'price': '6.50', 'prep_time': 1.5,
        'groups': [
            {'name': 'Bread', 'max': 1, 'options': ['Pita', 'Wrap']},
            {'name': 'Meat', 'max': 1, 'options': ['Chicken', 'Lamb']},
            {'name': 'Fillings', 'max': 2, 'options': ['Beans', 'Cheese', 'Salsa', 'Guacamole']},
            {'name': 'Sauce', 'max': 2, 'options': ['Garlic', 'Chilli', 'Tahini']},
        ],
    },
    {
        'id': 3, 'name': 'Rice Bowl', 'price': '8.00', 'prep_time': 2,
        'groups': [
            {'name': 'Base', 'max': 1, 'options': ['White Rice', 'Brown Rice']},
            {'name': 'Protein', 'max': 2, 'options': ['Chicken', 'Beef', 'Lamb']},
            {'name': 'Sides', 'max': 2, 'options': ['Egg', 'Corn', 'potato', 'Salad', 'Edamame']},
            {'name': 'Sauce', 'max': 2, 'options': ['Garlic', 'Chilli', 'Tahini']},
        ],
    },
]


def find_dish(dish_id):
    for d in DISHES:
        if d['id'] == dish_id:
            return d
    return None


def get_cart(request):
    """Return the cart from the session. Older cart items saved before
    quantities existed are treated as quantity 1."""
    items = request.session.get('cart', [])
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


def build_groups(dish, selected):
    """The dish's option groups, with each option marked as ticked or not,
    so the customise page can show the customer's current choices."""
    groups = []
    for group in dish['groups']:
        picked = selected.get(group['name'], [])
        groups.append({
            'name': group['name'],
            'max': group['max'],
            'options': [{'value': o, 'checked': o in picked} for o in group['options']],
        })
    return groups


def read_choices(request, dish):
    """Read the ticked options from the form. Returns (choices, error)."""
    choices = []
    error = None
    for group in dish['groups']:
        picked = [p for p in request.POST.getlist(group['name']) if p in group['options']]
        if len(picked) > group['max']:
            error = f"You can only pick up to {group['max']} for {group['name']}."
        if picked:
            choices.append({'group': group['name'], 'picked': picked})
    return choices, error


def menu(request):
    return render(request, 'orders/orders.html', {'dishes': DISHES, 'wait': current_wait_minutes()})


def customise(request, dish_id):
    dish = find_dish(dish_id)
    error = None
    selected = {}

    if request.method == 'POST' and dish:
        choices, error = read_choices(request, dish)
        if error is None:
            items = get_cart(request)
            items.append({
                'dish_id': dish['id'],
                'name': dish['name'],
                'price': dish['price'],
                'choices': choices,
                'quantity': 1,
            })
            save_cart(request, items)
            return redirect('cart')
        selected = {c['group']: c['picked'] for c in choices}

    return render(request, 'orders/customise.html', {
        'dish': dish,
        'groups': build_groups(dish, selected) if dish else [],
        'error': error,
    })


def edit_cart_item(request, index):
    """Change the options of an item already in the cart (SF-04)."""
    items = get_cart(request)
    if not 0 <= index < len(items):
        return redirect('cart')
    item = items[index]
    dish = find_dish(item['dish_id'])
    if dish is None:
        return redirect('cart')

    error = None
    selected = {c['group']: c['picked'] for c in item['choices']}

    if request.method == 'POST':
        choices, error = read_choices(request, dish)
        if error is None:
            item['choices'] = choices
            save_cart(request, items)
            return redirect('cart')
        selected = {c['group']: c['picked'] for c in choices}

    return render(request, 'orders/customise.html', {
        'dish': dish,
        'groups': build_groups(dish, selected),
        'error': error,
        'editing': True,
        'quantity': item['quantity'],
    })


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


def cart(request):
    items = get_cart(request)
    total = cart_summary(items)
    has_items_to_order = any(item['quantity'] > 0 for item in items)
    return render(request, 'orders/cart.html', {
        'items': items,
        'total': total,
        'max_quantity': MAX_QUANTITY,
        'has_items_to_order': has_items_to_order,
    })


def items_to_order(request):
    """Cart items with quantity above 0. Items set to 0 but not yet
    removed are left out of the order."""
    return [item for item in get_cart(request) if item['quantity'] > 0]


def prep_times_for(items):
    """Prep time in minutes of every unit in the order (2 burritos = [2, 2])."""
    prep_times = []
    for item in items:
        prep_times += [find_dish(item['dish_id'])['prep_time']] * item['quantity']
    return prep_times


def estimate_from_prep_times(prep_times):
    """Estimated minutes until ready, using the ready-time model (M3).

    If the model is unavailable, falls back to a simple rule: the slowest
    dish, plus a little for each extra item, plus time for the orders
    already in the queue.
    """
    orders_ahead = Order.objects.filter(status__in=['received', 'preparing']).count()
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
    typical_prep = max(dish['prep_time'] for dish in DISHES)
    return estimate_from_prep_times([typical_prep])


def make_minutes(items):
    """How long the kitchen needs to make every item in the order."""
    return sum(prep_times_for(items))


def pickup_slots(earliest):
    """Later pickup times the customer can choose: 15-minute steps after the
    earliest possible ready time, up to 2 hours ahead, before closing."""
    local = timezone.localtime(earliest)
    minutes_past_hour = local.minute + local.second / 60
    first = (local.replace(minute=0, second=0, microsecond=0)
             + timedelta(minutes=math.floor(minutes_past_hour / PICKUP_SLOT_MINUTES + 1) * PICKUP_SLOT_MINUTES))
    slots = []
    for i in range(PICKUP_SLOTS_OFFERED):
        slot = first + timedelta(minutes=i * PICKUP_SLOT_MINUTES)
        if slot.hour >= LAST_PICKUP_HOUR or slot.date() != local.date():
            break
        slots.append(slot)
    return slots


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
    if not items:
        return redirect('cart')
    if needs_identity(request):
        return ask_for_identity(request)
    total = cart_summary(items)

    now = timezone.now()
    wait = estimate_wait_minutes(items)
    earliest = now + timedelta(minutes=wait)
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
    if not items:
        return redirect('cart')
    if needs_identity(request):
        return ask_for_identity(request)
    total = cart_summary(items)

    now = timezone.now()
    wait = estimate_wait_minutes(items)
    pickup_time, pickup_asap = chosen_pickup(request, now + timedelta(minutes=wait))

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
                dish = find_dish(item['dish_id'])
                order_item = OrderItem.objects.create(
                    order=order,
                    dish_id=item['dish_id'],
                    dish_name=dish['name'],
                    price_at_order=Decimal(dish['price']),
                    quantity=item['quantity'],
                )
                for choice in item['choices']:
                    for option in choice['picked']:
                        OrderItemChoice.objects.create(
                            item=order_item, group_name=choice['group'], option_name=option)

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


def order_confirmation(request, order_id):
    """Step 3: show the order number and estimated wait."""
    order = get_object_or_404(Order, pk=order_id)
    placed_here = order.pk in request.session.get('my_orders', [])
    own_order = (order.customer is not None
                 and request.user.is_authenticated
                 and order.customer.user_id == request.user.pk)
    if not (placed_here or own_order):
        return redirect('menu')
    return render(request, 'orders/confirmation.html', {'order': order})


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
        if dish is None:
            skipped = True
            continue
        picked_by_group = {}
        for choice in past_item.choices.all():
            picked_by_group.setdefault(choice.group_name, []).append(choice.option_name)
        choices = []
        for group in dish['groups']:
            picked = [o for o in group['options'] if o in picked_by_group.get(group['name'], [])]
            skipped = skipped or len(picked) < len(picked_by_group.get(group['name'], []))
            if picked:
                choices.append({'group': group['name'], 'picked': picked[:group['max']]})
        items.append({
            'dish_id': dish['id'],
            'name': dish['name'],
            'price': dish['price'],
            'choices': choices,
            'quantity': min(past_item.quantity, MAX_QUANTITY),
        })
        added += past_item.quantity
    save_cart(request, items)

    messages.success(request, f'Added {added} item{"s" if added != 1 else ""} from order #{order.order_number} to your cart.')
    if skipped:
        messages.warning(request, 'Some dishes or options are no longer on the menu, so they were left out.')
    return redirect('cart')
