from datetime import datetime, timezone as dt_timezone
from decimal import Decimal
from unittest import mock
from zoneinfo import ZoneInfo

from django.test import TestCase as DjangoTestCase
from django.urls import reverse

from accounts.models import Customer
from inventory.models import DishIngredient, Ingredient, OptionIngredient, StockMovement
from . import ml, recommendations
from menu.models import Dish, Option, OptionGroup

from adminpanel.models import OpeningHours
from .models import Order, Review, SupportRequest


class TestCase(DjangoTestCase):
    """Most tests use the real clock, so the shop counts as open unless a test sets
    shop_always_open = False and controls the clock and the opening hours itself (AD-13)."""

    shop_always_open = True

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if cls.shop_always_open:
            patcher = mock.patch('orders.views.is_pickup_slot_available', return_value=True)
            patcher.start()
            cls.addClassCleanup(patcher.stop)


class EditCartTests(TestCase):
    """SF-04: change quantity, edit options, remove at quantity 0."""

    fixtures = ["menu"]

    def add_burrito(self, **choices):
        data = {'Wrap': 'Flour', 'Protein': 'Chicken', **choices}
        return self.client.post(reverse('customise', args=[1]), data)

    def cart(self):
        return self.client.session['cart']

    def test_new_item_starts_at_quantity_1(self):
        self.add_burrito()
        self.assertEqual(self.cart()[0]['quantity'], 1)

    def test_plus_and_minus_change_quantity_and_total(self):
        self.add_burrito()
        url = reverse('update_quantity', args=[0])
        self.client.post(url, {'action': 'increase'})
        self.client.post(url, {'action': 'increase'})
        self.assertEqual(self.cart()[0]['quantity'], 3)
        response = self.client.get(reverse('cart'))
        self.assertEqual(response.context['total'], '25.50')  # 3 x 8.50
        self.client.post(url, {'action': 'decrease'})
        self.assertEqual(self.cart()[0]['quantity'], 2)

    def test_minus_to_zero_shows_remove_option(self):
        self.add_burrito()
        self.client.post(reverse('update_quantity', args=[0]), {'action': 'decrease'})
        self.assertEqual(self.cart()[0]['quantity'], 0)
        response = self.client.get(reverse('cart'))
        self.assertContains(response, 'Remove this item from your order?')
        self.assertContains(response, 'Remove item')
        self.assertEqual(response.context['total'], '0.00')

    def test_quantity_never_goes_below_zero(self):
        self.add_burrito()
        url = reverse('update_quantity', args=[0])
        for _ in range(3):
            self.client.post(url, {'action': 'decrease'})
        self.assertEqual(self.cart()[0]['quantity'], 0)

    def test_remove_item(self):
        self.add_burrito()
        self.client.post(reverse('update_quantity', args=[0]), {'action': 'decrease'})
        self.client.post(reverse('remove_cart_item', args=[0]))
        self.assertEqual(self.cart(), [])

    def test_keep_puts_quantity_back_to_1(self):
        self.add_burrito()
        url = reverse('update_quantity', args=[0])
        self.client.post(url, {'action': 'decrease'})
        self.client.post(url, {'action': 'keep'})
        self.assertEqual(self.cart()[0]['quantity'], 1)

    def test_edit_page_shows_current_choices_ticked(self):
        self.add_burrito()
        response = self.client.get(reverse('edit_cart_item', args=[0]))
        flour = Option.objects.get(group__dish_id=1, group__name='Wrap', name='Flour')
        chicken = Option.objects.get(group__dish_id=1, group__name='Protein', name='Chicken')
        self.assertContains(response, f'name="opt-{flour.pk}" value="1"')
        self.assertContains(response, f'name="opt-{chicken.pk}" value="1"')
        self.assertContains(response, 'Save changes')

    def test_edit_saves_new_choices_and_keeps_quantity(self):
        self.add_burrito()
        self.client.post(reverse('update_quantity', args=[0]), {'action': 'increase'})
        self.client.post(reverse('edit_cart_item', args=[0]),
                         {'Wrap': 'Wholewheat', 'Protein': 'Beef', 'Sauce': ['Garlic', 'Chilli']})
        item = self.cart()[0]
        self.assertEqual(item['quantity'], 2)
        self.assertEqual(item['choices'], [
            {'group': 'Wrap', 'options': [{'name': 'Wholewheat', 'qty': 1}], 'label': 'Wholewheat'},
            {'group': 'Protein', 'options': [{'name': 'Beef', 'qty': 1}], 'label': 'Beef'},
            {'group': 'Sauce', 'options': [{'name': 'Garlic', 'qty': 1}, {'name': 'Chilli', 'qty': 1}], 'label': 'Garlic, Chilli'},
        ])

    def test_edit_still_requires_the_required_groups(self):
        self.add_burrito()
        response = self.client.post(reverse('edit_cart_item', args=[0]), {'Wrap': 'Wholewheat'})
        self.assertContains(response, 'Please choose at least 1 for Protein.')
        self.assertEqual(self.cart()[0]['choices'][0]['label'], 'Flour')   # unchanged

    def test_checkout_leaves_out_zero_quantity_items(self):
        self.client.post(reverse('guest_start'), {'phone': '91234567'})
        self.add_burrito()
        self.client.post(reverse('customise', args=[2]), {'Bread': 'Pita', 'Meat': 'Chicken'})
        self.client.post(reverse('update_quantity', args=[0]), {'action': 'decrease'})
        response = self.client.get(reverse('checkout'))
        self.assertEqual([i['name'] for i in response.context['items']], ['Kebab'])
        self.assertEqual(response.context['total'], '6.50')

    def test_quantity_buttons_need_post(self):
        self.add_burrito()
        response = self.client.get(reverse('update_quantity', args=[0]))
        self.assertEqual(response.status_code, 405)


class CheckoutPaymentTests(TestCase):
    """SF-08 / SF-09: checkout, simulated payment, saved order, confirmation."""

    fixtures = ["menu"]

    def setUp(self):
        # Most tests order as a guest, which needs a mobile number first.
        self.client.post(reverse('guest_start'), {'phone': '91234567'})

    def fill_cart(self):
        self.client.post(reverse('customise', args=[1]),
                         {'Wrap': 'Flour', 'Protein': 'Chicken', 'Fillings': ['Beans', 'Cheese']})
        self.client.post(reverse('update_quantity', args=[0]), {'action': 'increase'})  # 2 burritos
        self.client.post(reverse('customise', args=[2]), {'Bread': 'Pita', 'Meat': 'Chicken'})            # 1 kebab

    def pay(self):
        return self.client.post(reverse('payment'))

    def test_checkout_leads_to_payment_page(self):
        self.fill_cart()
        response = self.client.get(reverse('checkout'))
        self.assertRedirects(self.client.post(reverse('checkout'), {'pickup': 'asap'}), reverse('payment'))
        self.assertContains(response, 'Total: $23.50')
        self.assertEqual(Order.objects.count(), 0)  # nothing saved until payment

    def test_payment_page_shows_amount(self):
        self.fill_cart()
        response = self.client.get(reverse('payment'))
        self.assertContains(response, 'Pay $23.50')

    def test_paying_saves_order_clears_cart_and_redirects(self):
        self.fill_cart()
        response = self.pay()
        order = Order.objects.get()
        self.assertRedirects(response, reverse('order_confirmation', args=[order.pk]))
        self.assertEqual(order.status, 'received')
        self.assertIn(order.status, Order.CURRENT_STATUSES)
        self.assertEqual(order.payment_status, 'paid')
        self.assertEqual(order.total, Decimal('23.50'))
        self.assertEqual([(i.dish_name, i.quantity) for i in order.items.all()], [('Burrito', 2), ('Kebab', 1)])
        burrito = order.items.get(dish_name='Burrito')
        self.assertEqual(sorted((c.group_name, c.option_name) for c in burrito.choices.all()),
                         [('Fillings', 'Beans'), ('Fillings', 'Cheese'), ('Protein', 'Chicken'), ('Wrap', 'Flour')])
        self.assertEqual(self.client.session['cart'], [])

    @mock.patch('orders.ml.predict_ready_minutes', return_value=None)   # use the fallback rule
    def test_confirmation_shows_number_and_wait(self, _):
        self.fill_cart()
        response = self.client.get(self.pay().url)
        self.assertContains(response, '001')
        self.assertContains(response, 'Estimated wait: <strong>~4 min</strong>')  # burrito 2 + 2 extra items
        self.assertContains(response, 'Fillings: Beans, Cheese')

    def test_refreshing_confirmation_does_not_create_another_order(self):
        self.fill_cart()
        url = self.pay().url
        self.client.get(url)
        self.client.get(url)
        self.assertEqual(Order.objects.count(), 1)

    def test_empty_cart_cannot_pay(self):
        response = self.pay()
        self.assertRedirects(response, reverse('cart'))
        self.assertEqual(Order.objects.count(), 0)

    @mock.patch('orders.ml.predict_ready_minutes', return_value=None)   # use the fallback rule
    def test_wait_grows_with_orders_in_queue(self, _):
        for _ in range(3):
            self.client.post(reverse('customise', args=[2]), {'Bread': 'Pita', 'Meat': 'Chicken'})
            self.pay()
        waits = list(Order.objects.order_by('pk').values_list('estimated_wait_minutes', flat=True))
        self.assertEqual(waits, [2, 4, 6])  # kebab 1.5 min rounded up to 2, +2 per order ahead

    def test_order_numbers_run_001_to_999_then_repeat(self):
        self.assertEqual([Order(pk=n).order_number for n in (1, 2, 999, 1000, 1001)],
                         ['001', '002', '999', '001', '002'])

    def test_logged_in_order_is_linked_to_customer(self):
        self.client.session.flush()
        self.client.post(reverse('accounts:register'), {
            'nickname': 'Jia', 'age': 21, 'employment_status': 'student', 'username': 'jia',
            'password1': 'Burrito-Lover-26', 'password2': 'Burrito-Lover-26'})
        self.fill_cart()
        self.pay()
        order = Order.objects.get()
        self.assertEqual(order.customer, Customer.objects.get(nickname='Jia'))
        self.assertEqual(order.guest_contact, '')

    def test_guest_order_has_no_customer_but_keeps_phone(self):
        self.fill_cart()
        self.pay()
        order = Order.objects.get()
        self.assertIsNone(order.customer)
        self.assertEqual(order.guest_contact, '91234567')

    def test_other_people_cannot_view_your_confirmation(self):
        self.fill_cart()
        url = self.pay().url
        self.client.logout()
        self.client.session.flush()
        other = self.client_class()
        self.assertRedirects(other.get(url), reverse('menu'))


class GuestPhoneTests(TestCase):
    """SF-06: guests give a mobile number before ordering."""

    fixtures = ["menu"]

    def test_front_page_guest_button_goes_to_phone_page(self):
        response = self.client.get(reverse('home'))
        self.assertContains(response, reverse('guest_start'))

    def test_valid_number_goes_to_menu_and_is_remembered(self):
        response = self.client.post(reverse('guest_start'), {'phone': '+65 9123 4567'})
        self.assertRedirects(response, reverse('menu'))
        self.assertEqual(self.client.session['guest_phone'], '91234567')

    def test_invalid_numbers_are_rejected(self):
        for bad in ('', '1234', '61234567', '912345678', 'abcdefgh'):
            response = self.client.post(reverse('guest_start'), {'phone': bad})
            self.assertEqual(response.status_code, 200, bad)
            self.assertIn('phone', response.context['form'].errors, bad)
        self.assertNotIn('guest_phone', self.client.session)

    def test_guest_without_phone_is_asked_for_it_at_checkout(self):
        self.client.post(reverse('customise', args=[2]), {'Bread': 'Pita', 'Meat': 'Chicken'})
        for name in ('checkout', 'payment'):
            response = self.client.get(reverse(name))
            self.assertRedirects(response, f"{reverse('guest_start')}?next={reverse('checkout')}")
        response = self.client.post(reverse('guest_start'),
                                    {'phone': '81234567', 'next': reverse('checkout')})
        self.assertRedirects(response, reverse('checkout'))
        self.assertContains(self.client.get(reverse('checkout')), '81234567')

    def test_next_cannot_send_you_to_another_site(self):
        response = self.client.post(reverse('guest_start'),
                                    {'phone': '91234567', 'next': 'https://evil.example.com/'})
        self.assertRedirects(response, reverse('menu'))

    def test_logged_in_users_skip_the_phone_page(self):
        self.client.post(reverse('accounts:register'), {
            'nickname': 'Jia', 'age': 21, 'employment_status': 'student', 'username': 'jia',
            'password1': 'Burrito-Lover-26', 'password2': 'Burrito-Lover-26'})
        self.assertRedirects(self.client.get(reverse('guest_start')), reverse('menu'))


class OrderHistoryTests(TestCase):
    """SF-11: see the 10 most recent orders and order one again."""

    fixtures = ["menu"]

    def register(self, client, username):
        client.post(reverse('accounts:register'), {
            'nickname': username.title(), 'age': 21, 'employment_status': 'student',
            'username': username, 'password1': 'Burrito-Lover-26', 'password2': 'Burrito-Lover-26'})

    def place_order(self, client, dish_id=2, data=None, quantity=1):
        client.post(reverse('customise', args=[dish_id]), data or {'Bread': 'Pita', 'Meat': 'Chicken'})
        for _ in range(quantity - 1):
            client.post(reverse('update_quantity', args=[len(client.session['cart']) - 1]), {'action': 'increase'})
        client.post(reverse('payment'))
        return Order.objects.latest('pk')

    def setUp(self):
        self.register(self.client, 'jia')

    def test_history_needs_login(self):
        self.client.logout()
        response = self.client.get(reverse('order_history'))
        self.assertRedirects(response, f"{reverse('accounts:login')}?next={reverse('order_history')}")

    def test_shows_only_the_10_most_recent_newest_first(self):
        orders = [self.place_order(self.client) for _ in range(12)]
        response = self.client.get(reverse('order_history'))
        shown = list(response.context['orders'])
        self.assertEqual(shown, list(reversed(orders))[:10])
        self.assertContains(response, 'Order again', count=10)

    def test_shows_items_options_and_total(self):
        self.place_order(self.client, 1, {'Wrap': 'Flour', 'Protein': 'Chicken', 'Fillings': ['Beans', 'Cheese']}, quantity=2)
        response = self.client.get(reverse('order_history'))
        self.assertContains(response, '2 &times; Burrito')
        self.assertContains(response, 'Fillings: Beans, Cheese')
        self.assertContains(response, 'Total: $17.00')

    def test_other_customers_orders_are_not_shown(self):
        other = self.client_class()
        self.register(other, 'davin')
        self.place_order(other)
        response = self.client.get(reverse('order_history'))
        self.assertEqual(list(response.context['orders']), [])
        self.assertContains(response, "You haven't placed any orders yet.")

    def test_order_again_puts_items_back_in_cart(self):
        order = self.place_order(self.client, 1, {'Wrap': 'Flour', 'Protein': 'Beef', 'Fillings': ['Beans', 'Cheese']}, quantity=2)
        self.assertEqual(self.client.session['cart'], [])
        response = self.client.post(reverse('reorder', args=[order.pk]))
        self.assertRedirects(response, reverse('cart'), fetch_redirect_response=False)
        cart = self.client.session['cart']
        self.assertEqual(len(cart), 1)
        self.assertEqual(cart[0]['name'], 'Burrito')
        self.assertEqual(cart[0]['quantity'], 2)
        self.assertEqual(cart[0]['choices'], [
            {'group': 'Wrap', 'options': [{'name': 'Flour', 'qty': 1}], 'label': 'Flour'},
            {'group': 'Protein', 'options': [{'name': 'Beef', 'qty': 1}], 'label': 'Beef'},
            {'group': 'Fillings', 'options': [{'name': 'Beans', 'qty': 1}, {'name': 'Cheese', 'qty': 1}], 'label': 'Beans, Cheese'},
        ])
        cart_page = self.client.get(reverse('cart'))
        self.assertContains(cart_page, f'from order #{order.order_number} to your cart')
        self.assertEqual(cart_page.context['total'], '17.00')

    def test_order_again_adds_to_whats_already_in_the_cart(self):
        order = self.place_order(self.client)
        self.client.post(reverse('customise', args=[3]), {'Base': 'White Rice', 'Protein': 'Chicken'})
        self.client.post(reverse('reorder', args=[order.pk]))
        self.assertEqual([i['name'] for i in self.client.session['cart']], ['Rice Bowl', 'Kebab'])

    def test_reordered_cart_can_be_checked_out(self):
        order = self.place_order(self.client)
        self.client.post(reverse('reorder', args=[order.pk]))
        self.client.post(reverse('payment'))
        self.assertEqual(Order.objects.count(), 2)

    def test_cannot_reorder_someone_elses_order(self):
        other = self.client_class()
        self.register(other, 'davin')
        order = self.place_order(other)
        response = self.client.post(reverse('reorder', args=[order.pk]))
        self.assertEqual(response.status_code, 404)
        self.assertEqual(self.client.session.get('cart', []), [])

    def test_order_again_needs_post(self):
        order = self.place_order(self.client)
        self.assertEqual(self.client.get(reverse('reorder', args=[order.pk])).status_code, 405)

    def test_nav_shows_my_orders_link_when_logged_in(self):
        self.assertContains(self.client.get(reverse('menu')), reverse('order_history'))


class ReadyTimeModelTests(TestCase):
    """SF-07: the ready-time model (M3) and the actual ready time for AD-11."""

    fixtures = ["menu"]

    def setUp(self):
        self.client.post(reverse('guest_start'), {'phone': '91234567'})

    def order_kebab(self):
        self.client.post(reverse('customise', args=[2]), {'Bread': 'Pita', 'Meat': 'Chicken'})
        self.client.post(reverse('payment'))
        return Order.objects.latest('pk')

    def test_saved_model_file_loads(self):
        bundle = ml.load_model()
        self.assertIsNotNone(bundle, f'Model file missing or unreadable: {ml.MODEL_PATH}')
        self.assertEqual(bundle['features'], ['item_count', 'max_prep_time', 'total_prep_time',
                                              'orders_in_queue', 'hour_of_day', 'is_weekend'])

    def test_predictions_are_sensible(self):
        quiet = datetime(2026, 11, 11, 7, 0, tzinfo=dt_timezone.utc)    # Wed 3pm Singapore
        lunch = datetime(2026, 11, 11, 4, 30, tzinfo=dt_timezone.utc)   # Wed 12:30pm Singapore
        one_kebab_quiet = ml.predict_ready_minutes([1.5], 0, quiet)
        three_items_lunch = ml.predict_ready_minutes([2, 2, 1.5], 4, lunch)
        busier = ml.predict_ready_minutes([2, 2, 1.5], 8, lunch)
        self.assertTrue(1.5 <= one_kebab_quiet <= 6, one_kebab_quiet)
        self.assertGreater(three_items_lunch, one_kebab_quiet)
        self.assertGreater(busier, three_items_lunch)

    def test_features_use_singapore_time(self):
        when = datetime(2026, 11, 14, 4, 30, tzinfo=dt_timezone.utc)   # Sat 12:30pm in Singapore
        features = ml.build_features([2, 1.5, 1.5], 3, when)
        self.assertEqual(features, {'item_count': 3, 'max_prep_time': 2, 'total_prep_time': 5.0,
                                    'orders_in_queue': 3, 'hour_of_day': 12, 'is_weekend': 1})

    @mock.patch('orders.ml.predict_ready_minutes', return_value=21.6)
    def test_payment_saves_the_models_prediction(self, predict):
        order = self.order_kebab()
        self.assertEqual(order.estimated_wait_minutes, 22)
        predict.assert_called_once_with([2], 0)
        page = self.client.get(reverse('order_confirmation', args=[order.pk]))
        self.assertContains(page, 'Estimated wait: <strong>~22 min</strong>')

    @mock.patch('orders.ml.predict_ready_minutes', return_value=0.4)
    def test_prediction_is_never_below_the_slowest_dish(self, _):
        self.assertEqual(self.order_kebab().estimated_wait_minutes, 2)   # kebab 1.5 min, rounded up

    def test_falls_back_to_rule_when_model_is_missing(self):
        with mock.patch.object(ml, '_bundle', None), mock.patch.object(ml, '_load_failed', True):
            self.assertIsNone(ml.predict_ready_minutes([5], 0))
            self.assertEqual(self.order_kebab().estimated_wait_minutes, 2)   # kebab 1.5 min rounded up, empty queue

    def test_actual_ready_at_is_set_when_staff_mark_ready(self):
        order = self.order_kebab()
        self.assertIsNone(order.actual_ready_at)
        order.status = 'preparing'
        order.save(update_fields=['status'])             # the same way the staff order queue saves
        order.refresh_from_db()
        self.assertIsNone(order.actual_ready_at)
        order.status = 'ready'
        order.save(update_fields=['status'])
        order.refresh_from_db()
        self.assertIsNotNone(order.actual_ready_at)
        self.assertIsNotNone(order.actual_ready_minutes)
        first = order.actual_ready_at
        order.status = 'collected'
        order.save(update_fields=['status'])
        order.refresh_from_db()
        self.assertEqual(order.actual_ready_at, first)  # not overwritten later


SG = ZoneInfo('Asia/Singapore')


def sg(hour, minute, second=0):
    """A fixed time on Wed 11 Nov 2026, Singapore time."""
    return datetime(2026, 11, 11, hour, minute, second, tzinfo=SG)


class PickupTimeTests(TestCase):
    """SF-07: estimate at checkout, pickup time choice and kitchen priority."""

    fixtures = ["menu"]
    shop_always_open = False

    def setUp(self):
        self.client.post(reverse('guest_start'), {'phone': '91234567'})
        # 2 burritos + 1 kebab, 2 min each = 6 min to make
        self.client.post(reverse('customise', args=[1]), {'Wrap': 'Flour', 'Protein': 'Chicken'})
        self.client.post(reverse('update_quantity', args=[0]), {'action': 'increase'})
        self.client.post(reverse('customise', args=[2]), {'Bread': 'Pita', 'Meat': 'Chicken'})

    def at(self, when, predicted=10.2):
        """Freeze the clock and the model's prediction (10.2 -> 11 min)."""
        clock = mock.patch('django.utils.timezone.now', return_value=when)
        model = mock.patch('orders.ml.predict_ready_minutes', return_value=predicted)
        clock.start(); model.start()
        self.addCleanup(clock.stop); self.addCleanup(model.stop)

    def test_checkout_shows_estimate_and_pickup_times(self):
        self.at(sg(12, 7))
        response = self.client.get(reverse('checkout'))
        self.assertContains(response, 'Estimated ready in <strong>~11 min</strong>')
        self.assertContains(response, 'As soon as possible (around 12:18 p.m.)')
        values = [slot['value'] for slot in response.context['slots']]
        self.assertEqual(values[0], '2026-11-11T12:30')     # first 15-minute step after 12:18
        self.assertEqual(values[-1], '2026-11-11T14:15')    # 8 slots, up to 2 hours ahead
        self.assertEqual(len(values), 8)

    def test_asap_order_gets_pickup_time_and_kitchen_start(self):
        self.at(sg(12, 7))
        self.client.post(reverse('checkout'), {'pickup': 'asap'})
        self.client.post(reverse('payment'))
        order = Order.objects.get()
        self.assertTrue(order.pickup_asap)
        self.assertEqual(order.estimated_wait_minutes, 11)
        self.assertEqual(order.pickup_time, sg(12, 18))
        # 12:18 - (5 min buffer + 6 min to make) = 12:07
        self.assertEqual(order.kitchen_start_at, sg(12, 7))
        page = self.client.get(reverse('order_confirmation', args=[order.pk]))
        self.assertContains(page, 'Pickup time: <strong>12:18 p.m.</strong>')
        self.assertContains(page, 'Estimated wait: <strong>~11 min</strong>')

    def test_later_pickup_time_sets_kitchen_priority(self):
        self.at(sg(12, 7))
        self.assertRedirects(self.client.post(reverse('checkout'), {'pickup': '2026-11-11T13:00'}),
                             reverse('payment'))
        self.assertContains(self.client.get(reverse('payment')), 'Pickup: <strong>1:00 p.m.</strong>')
        self.client.post(reverse('payment'))
        order = Order.objects.get()
        self.assertFalse(order.pickup_asap)
        self.assertEqual(order.pickup_time, sg(13, 0))
        # 13:00 - (5 + 6) min = 12:49
        self.assertEqual(order.kitchen_start_at, sg(12, 49))
        page = self.client.get(reverse('order_confirmation', args=[order.pk]))
        self.assertContains(page, "We'll have it ready for you at 1:00 p.m.")

    def test_kitchen_never_starts_before_the_order_is_placed(self):
        self.at(sg(12, 7), predicted=3)   # ready by 12:10, but 10.5 min of work + buffer
        self.client.post(reverse('payment'))
        self.assertEqual(Order.objects.get().kitchen_start_at, sg(12, 7))

    def test_unavailable_pickup_time_is_rejected(self):
        self.at(sg(12, 7))
        response = self.client.post(reverse('checkout'), {'pickup': '2026-11-11T12:15'})  # before ready
        self.assertContains(response, 'That pickup time is no longer available')
        self.assertNotIn('pickup_choice', self.client.session)

    def test_chosen_time_that_is_now_too_early_becomes_asap(self):
        self.at(sg(12, 7))
        self.client.post(reverse('checkout'), {'pickup': '2026-11-11T12:30'})
        mock.patch.stopall()
        self.at(sg(12, 25))            # customer waited on the payment page
        self.client.post(reverse('payment'))
        order = Order.objects.get()
        self.assertTrue(order.pickup_asap)
        self.assertEqual(order.pickup_time, sg(12, 36))

    def test_last_pickup_time_is_the_closing_time(self):
        self.at(sg(20, 40))                       # ready 20:51; shop closes at 21:00
        response = self.client.get(reverse('checkout'))
        self.assertEqual([slot['value'] for slot in response.context['slots']], ['2026-11-11T21:00'])

    def test_no_later_times_when_the_next_step_is_after_closing(self):
        self.at(sg(20, 50))                       # ready 21:01 is after closing
        response = self.client.get(reverse('checkout'))
        self.assertContains(response, "We&#x27;re closed right now.")

    def test_checkout_is_blocked_before_opening(self):
        self.at(sg(9, 30))
        response = self.client.get(reverse('checkout'))
        self.assertContains(response, "We&#x27;re closed right now. We open at 11:00 a.m.")
        self.assertNotContains(response, 'name="pickup"')
        self.assertNotContains(response, 'Continue to payment')

    def test_checkout_is_blocked_after_closing_until_tomorrow(self):
        self.at(sg(21, 40))
        response = self.client.get(reverse('checkout'))
        self.assertContains(response, "We open tomorrow at 11:00 a.m.")

    def test_closed_day_names_the_next_open_day(self):
        OpeningHours.objects.filter(weekday__in=[2, 3]).update(is_closed=True)   # Wed, Thu
        self.at(sg(12, 7))
        response = self.client.get(reverse('checkout'))
        self.assertContains(response, "We open on Friday at 11:00 a.m.")

    def test_posting_a_pickup_time_while_closed_does_nothing(self):
        self.at(sg(9, 30))
        response = self.client.post(reverse('checkout'), {'pickup': 'asap'})
        self.assertContains(response, "closed right now")
        self.assertNotIn('pickup_choice', self.client.session)

    def test_payment_is_refused_while_closed(self):
        self.at(sg(9, 30))
        self.assertRedirects(self.client.get(reverse('payment')), reverse('checkout'))
        self.client.post(reverse('payment'))
        self.assertEqual(Order.objects.count(), 0)

    def test_chosen_time_outside_hours_cannot_be_paid(self):
        self.at(sg(12, 7))
        self.client.post(reverse('checkout'), {'pickup': '2026-11-11T13:00'})
        OpeningHours.objects.filter(weekday=2).update(is_closed=True)           # staff close the shop meanwhile
        self.assertRedirects(self.client.post(reverse('payment')), reverse('checkout'))
        self.assertEqual(Order.objects.count(), 0)

    def test_staff_queue_order_follows_kitchen_start_time(self):
        self.at(sg(12, 7))
        self.client.post(reverse('checkout'), {'pickup': '2026-11-11T13:00'})
        self.client.post(reverse('payment'))                 # placed first, starts 12:49:30
        self.client.post(reverse('customise', args=[2]), {'Bread': 'Pita', 'Meat': 'Chicken'})
        self.client.post(reverse('checkout'), {'pickup': 'asap'})
        self.client.post(reverse('payment'))                 # placed second, starts now
        queue = list(Order.objects.filter(status__in=Order.CURRENT_STATUSES))
        self.assertEqual([o.pickup_asap for o in queue], [True, False])


class LiveEstimateTests(TestCase):
    """The home and menu pages show a live estimate instead of a fixed '15 min'."""

    fixtures = ["menu"]

    @mock.patch('orders.ml.predict_ready_minutes', return_value=6.3)
    def test_menu_and_home_show_live_estimate(self, _):
        self.assertContains(self.client.get(reverse('menu')), 'Estimated wait right now: ~7 min')
        home = self.client.get(reverse('home'))
        self.assertContains(home, 'Estimated Waiting Time: ~7 min')
        self.assertNotContains(home, '15-20 min')


class LiveEstimateQueueTests(TestCase):
    """Only orders the kitchen should already be making count as 'ahead'."""

    fixtures = ["menu"]

    def make_order(self, kitchen_start_at):
        return Order.objects.create(total='6.50', estimated_wait_minutes=5, status='received',
                                    kitchen_start_at=kitchen_start_at)

    def test_order_booked_for_hours_later_does_not_raise_the_wait(self):
        from django.utils import timezone as tz
        from datetime import timedelta
        from .views import estimate_from_prep_times
        with mock.patch('orders.ml.predict_ready_minutes', return_value=None):
            empty = estimate_from_prep_times([2])
            self.make_order(tz.now() + timedelta(hours=3))
            self.assertEqual(estimate_from_prep_times([2]), empty)
            self.make_order(tz.now() - timedelta(minutes=1))
            self.assertEqual(estimate_from_prep_times([2]), empty + 2)

    def test_order_without_start_time_still_counts(self):
        from .views import estimate_from_prep_times
        with mock.patch('orders.ml.predict_ready_minutes', return_value=None):
            empty = estimate_from_prep_times([2])
            self.make_order(None)
            self.assertEqual(estimate_from_prep_times([2]), empty + 2)


class MenuFromDatabaseTests(TestCase):
    """SF-01/02: the storefront reads the menu staff manage in the admin panel."""

    fixtures = ["menu"]

    def option(self, dish_id, group, name):
        return Option.objects.get(group__dish_id=dish_id, group__name=group, name=name)

    def test_menu_shows_dishes_from_the_database_by_category(self):
        response = self.client.get(reverse('menu'))
        labels = [label for label, _ in response.context['sections']]
        self.assertEqual(labels, ['Main', 'Side', 'Drink'])
        for name in ('Burrito', 'Kebab', 'Rice Bowl', 'Fries', 'Iced Lemon Tea'):
            self.assertContains(response, name)

    def test_new_dish_created_by_staff_appears_and_sold_out_dish_is_greyed_out(self):
        Dish.objects.create(name='Quesadilla', base_price='7.00', prep_time_minutes=3)
        nachos = Dish.objects.get(name='Nachos')
        nachos.is_available = False
        nachos.save()
        response = self.client.get(reverse('menu'))
        self.assertContains(response, 'Quesadilla')
        self.assertContains(response, 'Nachos')
        self.assertContains(response, 'Sold out')
        self.assertNotContains(response, reverse('customise', args=[nachos.pk]))

    def test_dish_is_sold_out_when_every_option_of_a_required_group_is(self):
        Option.objects.filter(group__dish_id=2, group__name='Bread').update(is_available=False)
        response = self.client.get(reverse('menu'))
        self.assertContains(response, 'Kebab')
        self.assertNotContains(response, reverse('customise', args=[2]))
        self.assertContains(response, 'Sold out')
        posted = self.client.post(reverse('customise', args=[2]), {'Meat': 'Chicken'})
        self.assertContains(posted, 'Kebab is sold out right now')
        self.assertEqual(self.client.session.get('cart', []), [])

    def test_one_wrap_left_keeps_the_dish_orderable(self):
        Option.objects.filter(group__dish_id=2, group__name='Bread', name='Pita').update(is_available=False)
        self.assertContains(self.client.get(reverse('menu')), reverse('customise', args=[2]))

    def test_optional_group_sold_out_does_not_block_the_dish(self):
        Option.objects.filter(group__dish_id=2, group__name='Sauce').update(is_available=False)
        self.assertContains(self.client.get(reverse('menu')), reverse('customise', args=[2]))

    def test_sold_out_dishes_are_listed_after_available_ones(self):
        Dish.objects.filter(name='Burrito').update(is_available=False)
        mains = dict(self.client.get(reverse('menu')).context['sections'])['Main']
        self.assertEqual([d.name for d in mains][-1], 'Burrito')

    def test_extra_portion_text_only_when_group_allows_extras(self):
        page = self.client.get(reverse('customise', args=[2])).content.decode()
        bread = page.split('data-name="Bread"')[1].split('data-name="Meat"')[0]
        meat = page.split('data-name="Meat"')[1].split('data-name="Fillings"')[0]
        self.assertIn('Choose 1.', bread)
        self.assertNotIn('extra portions are charged', bread)
        self.assertIn('extra portions are charged', meat)
        sauce = page.split('data-name="Sauce"')[1]
        self.assertIn('Choose up to 2.', sauce)
        self.assertNotIn('extra portions are charged', sauce)

    def test_sold_out_dish_cannot_be_added(self):
        Dish.objects.filter(pk=2).update(is_available=False)
        response = self.client.post(reverse('customise', args=[2]), {'Bread': 'Pita', 'Meat': 'Chicken'})
        self.assertContains(response, 'Kebab is sold out right now')
        self.assertEqual(self.client.session.get('cart', []), [])

    def test_sold_out_option_is_greyed_out_and_rejected(self):
        lamb = self.option(2, 'Meat', 'Lamb')
        lamb.is_available = False
        lamb.save()
        page = self.client.get(reverse('customise', args=[2]))
        self.assertContains(page, 'Lamb')
        self.assertContains(page, 'option-sold-out')
        self.assertContains(page, 'badge text-bg-secondary">Sold out')
        self.assertNotContains(page, f'name="opt-{lamb.pk}"')
        response = self.client.post(reverse('customise', args=[2]), {'Bread': 'Pita', f'opt-{lamb.pk}': 1})
        self.assertContains(response, 'Lamb is sold out.')

    def test_dish_without_options_can_be_added(self):
        self.client.post(reverse('customise', args=[4]), {})            # Fries
        item = self.client.session['cart'][0]
        self.assertEqual((item['name'], item['price'], item['choices']), ('Fries', '3.00', []))

    def test_extra_portions_above_the_limit_are_charged(self):
        beans, cheese, salsa = (self.option(1, 'Fillings', n) for n in ('Beans', 'Cheese', 'Salsa'))
        wrap, chicken = self.option(1, 'Wrap', 'Flour'), self.option(1, 'Protein', 'Chicken')
        self.client.post(reverse('customise', args=[1]), {
            f'opt-{wrap.pk}': 1, f'opt-{chicken.pk}': 1,
            f'opt-{beans.pk}': 2, f'opt-{cheese.pk}': 1, f'opt-{salsa.pk}': 1,   # 4 fillings, 3 included
        })
        item = self.client.session['cart'][0]
        self.assertEqual(item['price'], '9.00')                                   # 8.50 + 1 extra filling 0.50
        self.assertEqual(item['notes'], ['Fillings: 1 extra portion (+$0.50)'])
        self.assertIn({'group': 'Fillings', 'label': 'Beans \u00d72, Cheese, Salsa',
                       'options': [{'name': 'Beans', 'qty': 2}, {'name': 'Cheese', 'qty': 1},
                                   {'name': 'Salsa', 'qty': 1}]}, item['choices'])

    def test_double_protein_is_charged_at_the_protein_price(self):
        wrap, chicken = self.option(1, 'Wrap', 'Flour'), self.option(1, 'Protein', 'Chicken')
        self.client.post(reverse('customise', args=[1]), {f'opt-{wrap.pk}': 1, f'opt-{chicken.pk}': 2})
        self.assertEqual(self.client.session['cart'][0]['price'], '10.50')        # 8.50 + 2.00

    def test_cheapest_portions_are_the_charged_ones(self):
        # Rice bowl protein: 2 included. Chicken 2.00 extra portion vs Beef 3.00.
        beef = self.option(3, 'Protein', 'Beef')
        beef.extra_portion_price = '3.00'
        beef.save()
        base, chicken = self.option(3, 'Base', 'White Rice'), self.option(3, 'Protein', 'Chicken')
        self.client.post(reverse('customise', args=[3]), {f'opt-{base.pk}': 1, f'opt-{beef.pk}': 2,
                                                          f'opt-{chicken.pk}': 1})
        self.assertEqual(self.client.session['cart'][0]['price'], '10.00')        # 8.00 + one chicken portion 2.00

    def test_option_extra_price_counts_per_portion(self):
        guac = self.option(1, 'Fillings', 'Guacamole')
        guac.extra_price = '1.00'
        guac.save()
        wrap, chicken = self.option(1, 'Wrap', 'Flour'), self.option(1, 'Protein', 'Chicken')
        self.client.post(reverse('customise', args=[1]), {f'opt-{wrap.pk}': 1, f'opt-{chicken.pk}': 1,
                                                          f'opt-{guac.pk}': 2})
        self.assertEqual(self.client.session['cart'][0]['price'], '10.50')        # 8.50 + 2 x 1.00

    def test_at_most_three_portions_of_one_option(self):
        wrap, chicken = self.option(1, 'Wrap', 'Flour'), self.option(1, 'Protein', 'Chicken')
        response = self.client.post(reverse('customise', args=[1]), {f'opt-{wrap.pk}': 1, f'opt-{chicken.pk}': 5})
        self.assertContains(response, 'You can have at most 3 portions of Chicken.')

    def test_option_without_extra_portions_is_limited_to_one(self):
        wrap, chicken = self.option(1, 'Wrap', 'Flour'), self.option(1, 'Protein', 'Chicken')
        response = self.client.post(reverse('customise', args=[1]), {f'opt-{wrap.pk}': 2, f'opt-{chicken.pk}': 1})
        self.assertContains(response, 'Flour can only be ordered once.')
        self.assertEqual(self.client.session.get('cart', []), [])

    def test_group_limit_cannot_be_passed_with_options_that_have_no_extras(self):
        flour, whole = self.option(1, 'Wrap', 'Flour'), self.option(1, 'Wrap', 'Wholewheat')
        chicken = self.option(1, 'Protein', 'Chicken')
        response = self.client.post(reverse('customise', args=[1]),
                                    {f'opt-{flour.pk}': 1, f'opt-{whole.pk}': 1, f'opt-{chicken.pk}': 1})
        self.assertContains(response, 'Please choose at most 1 for Wrap.')

    def test_full_group_locks_the_other_tick_boxes_in_the_page_script(self):
        page = self.client.get(reverse('customise', args=[1]))
        self.assertContains(page, 'option-locked')

    def test_group_cap_stops_too_many_portions(self):
        OptionGroup.objects.filter(dish_id=1, name='Fillings').update(max_portions=4)
        beans, cheese, salsa = (self.option(1, 'Fillings', n) for n in ('Beans', 'Cheese', 'Salsa'))
        wrap, chicken = self.option(1, 'Wrap', 'Flour'), self.option(1, 'Protein', 'Chicken')
        response = self.client.post(reverse('customise', args=[1]), {
            f'opt-{wrap.pk}': 1, f'opt-{chicken.pk}': 1,
            f'opt-{beans.pk}': 3, f'opt-{cheese.pk}': 1, f'opt-{salsa.pk}': 1})
        self.assertContains(response, 'Please choose at most 4 portions for Fillings.')
        self.assertEqual(self.client.session.get('cart', []), [])

    def test_group_cap_allows_up_to_the_cap(self):
        OptionGroup.objects.filter(dish_id=1, name='Protein').update(max_portions=2)
        wrap, chicken = self.option(1, 'Wrap', 'Flour'), self.option(1, 'Protein', 'Chicken')
        self.client.post(reverse('customise', args=[1]), {f'opt-{wrap.pk}': 1, f'opt-{chicken.pk}': 2})
        self.assertEqual(self.client.session['cart'][0]['price'], '10.50')

    def test_staff_can_set_a_group_cap(self):
        from menu.forms import OptionGroupForm
        dish = Dish.objects.get(pk=1)
        ok = OptionGroupForm({'name': 'Toppings', 'min_choices': 0, 'max_choices': 1, 'max_portions': 2}, dish=dish)
        self.assertTrue(ok.is_valid(), ok.errors)
        low = OptionGroupForm({'name': 'Toppings', 'min_choices': 0, 'max_choices': 3, 'max_portions': 2}, dish=dish)
        self.assertFalse(low.is_valid())
        none = OptionGroupForm({'name': 'Toppings', 'min_choices': 0, 'max_choices': 1}, dish=dish)
        self.assertTrue(none.is_valid(), none.errors)
        self.assertIsNone(none.cleaned_data['max_portions'])

    def make_lamb_exclusive(self):
        Option.objects.filter(group__dish_id=1, name='Lamb').update(exclusive=True)

    def test_exclusive_option_cannot_be_combined_with_others_in_its_group(self):
        self.make_lamb_exclusive()
        wrap, lamb, chicken = (self.option(1, g, n) for g, n in (('Wrap', 'Flour'), ('Protein', 'Lamb'), ('Protein', 'Chicken')))
        response = self.client.post(reverse('customise', args=[1]),
                                    {f'opt-{wrap.pk}': 1, f'opt-{lamb.pk}': 1, f'opt-{chicken.pk}': 1})
        self.assertContains(response, "Lamb can&#x27;t be combined with other options.")
        self.assertEqual(self.client.session.get('cart', []), [])

    def test_exclusive_option_on_its_own_is_fine_but_only_once(self):
        self.make_lamb_exclusive()
        wrap, lamb = self.option(1, 'Wrap', 'Flour'), self.option(1, 'Protein', 'Lamb')
        response = self.client.post(reverse('customise', args=[1]), {f'opt-{wrap.pk}': 1, f'opt-{lamb.pk}': 2})
        self.assertContains(response, 'Lamb can only be ordered once.')
        self.client.post(reverse('customise', args=[1]), {f'opt-{wrap.pk}': 1, f'opt-{lamb.pk}': 1})
        self.assertEqual(len(self.client.session['cart']), 1)

    def test_customise_page_marks_an_exclusive_option(self):
        self.make_lamb_exclusive()
        page = self.client.get(reverse('customise', args=[1]))
        self.assertContains(page, "Can't be combined with other options")
        self.assertContains(page, 'data-exclusive="1"')

    def test_staff_switching_extra_portions_on_allows_several(self):
        wrap, chicken = self.option(1, 'Wrap', 'Flour'), self.option(1, 'Protein', 'Chicken')
        wrap.allow_extra_portions = True
        wrap.save()
        self.client.post(reverse('customise', args=[1]), {f'opt-{wrap.pk}': 2, f'opt-{chicken.pk}': 1})
        self.assertEqual(self.client.session['cart'][0]['choices'][0]['options'], [{'name': 'Flour', 'qty': 2}])

    def test_staff_switching_extra_portions_off_limits_the_option(self):
        wrap, chicken = self.option(1, 'Wrap', 'Flour'), self.option(1, 'Protein', 'Chicken')
        chicken.allow_extra_portions = False
        chicken.save()
        response = self.client.post(reverse('customise', args=[1]), {f'opt-{wrap.pk}': 1, f'opt-{chicken.pk}': 2})
        self.assertContains(response, 'Chicken can only be ordered once.')

    def test_customise_page_shows_a_tick_box_or_a_number_box(self):
        wrap, chicken = self.option(1, 'Wrap', 'Flour'), self.option(1, 'Protein', 'Chicken')
        page = self.client.get(reverse('customise', args=[1]))
        self.assertContains(page, f'type="checkbox" class="form-check-input portion-input m-0"\n                           id="opt-{wrap.pk}"')
        self.assertContains(page, f'type="number" class="form-control form-control-sm portion-input" style="width: 5rem;"\n                           id="opt-{chicken.pk}"')

    def test_required_group_must_be_chosen(self):
        response = self.client.post(reverse('customise', args=[2]), {'Bread': 'Pita'})
        self.assertContains(response, 'Please choose at least 1 for Meat.')

    def test_price_changes_in_admin_update_the_cart(self):
        self.client.post(reverse('customise', args=[4]), {})
        Dish.objects.filter(pk=4).update(base_price='3.50')
        self.assertEqual(self.client.get(reverse('cart')).context['total'], '3.50')

    def test_item_sold_out_after_adding_blocks_checkout(self):
        self.client.post(reverse('guest_start'), {'phone': '91234567'})
        self.client.post(reverse('customise', args=[2]), {'Bread': 'Pita', 'Meat': 'Lamb'})
        Option.objects.filter(group__dish_id=2, name='Lamb').update(is_available=False)
        cart = self.client.get(reverse('cart'))
        self.assertContains(cart, 'Lamb is sold out. Please edit this item.')
        self.assertFalse(cart.context['has_items_to_order'])
        self.assertRedirects(self.client.get(reverse('checkout')), reverse('cart'))
        self.client.post(reverse('payment'))
        self.assertEqual(Order.objects.count(), 0)

    def test_item_sold_out_when_required_group_runs_out_blocks_checkout(self):
        self.client.post(reverse('guest_start'), {'phone': '91234567'})
        self.client.post(reverse('customise', args=[2]), {'Bread': 'Pita', 'Meat': 'Lamb'})
        Option.objects.filter(group__dish_id=2, group__name='Bread').update(is_available=False)
        cart = self.client.get(reverse('cart'))
        self.assertContains(cart, 'Kebab is sold out.')
        self.assertFalse(cart.context['has_items_to_order'])

    def test_order_saves_extra_charges_and_portions(self):
        self.client.post(reverse('guest_start'), {'phone': '91234567'})
        wrap, chicken = self.option(1, 'Wrap', 'Flour'), self.option(1, 'Protein', 'Chicken')
        self.client.post(reverse('customise', args=[1]), {f'opt-{wrap.pk}': 1, f'opt-{chicken.pk}': 2})
        self.client.post(reverse('payment'))
        order = Order.objects.get()
        item = order.items.get()
        self.assertEqual(item.price_at_order, Decimal('10.50'))
        self.assertEqual(order.total, Decimal('10.50'))
        self.assertEqual(item.choices.get(option_name='Chicken').quantity, 2)
        page = self.client.get(reverse('order_confirmation', args=[order.pk]))
        self.assertContains(page, 'Chicken &times;2')

    def test_order_again_keeps_portions(self):
        self.client.post(reverse('accounts:register'), {
            'nickname': 'Jia', 'age': 21, 'employment_status': 'student', 'username': 'jia',
            'password1': 'Burrito-Lover-26', 'password2': 'Burrito-Lover-26'})
        wrap, chicken = self.option(1, 'Wrap', 'Flour'), self.option(1, 'Protein', 'Chicken')
        self.client.post(reverse('customise', args=[1]), {f'opt-{wrap.pk}': 1, f'opt-{chicken.pk}': 2})
        self.client.post(reverse('payment'))
        self.client.post(reverse('reorder', args=[Order.objects.get().pk]))
        item = self.client.session['cart'][0]
        self.assertEqual(item['price'], '10.50')
        self.assertIn({'group': 'Protein', 'options': [{'name': 'Chicken', 'qty': 2}], 'label': 'Chicken \u00d72'},
                      item['choices'])

    def test_old_style_cart_is_cleared(self):
        session = self.client.session
        session['cart'] = [{'dish_id': 1, 'name': 'Burrito', 'price': '8.50', 'quantity': 1,
                            'choices': [{'group': 'Wrap', 'picked': ['Flour']}]}]
        session.save()
        self.assertEqual(self.client.get(reverse('cart')).context['items'], [])

    def test_staff_can_mark_an_option_as_combo_only(self):
        from menu.forms import OptionForm
        group = Option.objects.get(group__dish_id=1, name='Beans').group
        on = OptionForm({'name': 'Combo', 'extra_price': '1', 'exclusive': 'on', 'is_available': 'on'}, group=group)
        self.assertTrue(on.is_valid(), on.errors)
        self.assertTrue(on.cleaned_data['exclusive'])
        off = OptionForm({'name': 'Single', 'extra_price': '0', 'is_available': 'on'}, group=group)
        self.assertTrue(off.is_valid(), off.errors)
        self.assertFalse(off.cleaned_data['exclusive'])

    def test_staff_can_allow_extra_portions(self):
        from menu.forms import OptionForm
        group = Option.objects.get(group__dish_id=1, name='Beans').group
        form = OptionForm({'name': 'Corn', 'extra_price': '0', 'allow_extra_portions': 'on',
                           'extra_portion_price': '0.40', 'is_available': 'on'}, group=group)
        self.assertTrue(form.is_valid(), form.errors)
        self.assertTrue(form.cleaned_data['allow_extra_portions'])
        off = OptionForm({'name': 'Peas', 'extra_price': '0', 'is_available': 'on'}, group=group)
        self.assertTrue(off.is_valid(), off.errors)
        self.assertFalse(off.cleaned_data['allow_extra_portions'])

    def test_staff_can_set_extra_portion_price(self):
        from menu.forms import OptionForm
        group = Option.objects.get(group__dish_id=1, name='Beans').group
        form = OptionForm({'name': 'Corn', 'extra_price': '0', 'extra_portion_price': '0.40',
                           'is_available': True}, group=group)
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data['extra_portion_price'], Decimal('0.40'))


class RecommendationTests(TestCase):
    """SF-12: recommend a main from the profile (new customers) or order history (3+ orders)."""

    fixtures = ["menu"]

    def register(self, employment_status='student', age=20, username='jia'):
        self.client.post(reverse('accounts:register'), {
            'nickname': username.title(), 'age': age, 'employment_status': employment_status,
            'username': username, 'password1': 'Burrito-Lover-26', 'password2': 'Burrito-Lover-26'})

    def order(self, dish_id, data, quantity=1, status='collected'):
        self.client.post(reverse('customise', args=[dish_id]), data)
        for _ in range(quantity - 1):
            self.client.post(reverse('update_quantity', args=[0]), {'action': 'increase'})
        self.client.post(reverse('payment'))
        Order.objects.filter(pk=Order.objects.latest('pk').pk).update(status=status)

    def burrito(self, quantity=1, **kw):
        self.order(1, {'Wrap': 'Flour', 'Protein': 'Chicken'}, quantity, **kw)

    def kebab(self, quantity=1, **kw):
        self.order(2, {'Bread': 'Pita', 'Meat': 'Chicken'}, quantity, **kw)

    def rice_bowl(self, quantity=1, **kw):
        self.order(3, {'Base': 'White Rice', 'Protein': 'Chicken'}, quantity, **kw)

    def recommendation(self):
        response = self.client.get(reverse('menu'))
        rec = response.context['recommended']
        return (rec.name if rec else None), response.context['recommended_reason'], response

    def test_saved_model_loads_and_predicts_a_dish(self):
        bundle = recommendations.load_model()
        self.assertIsNotNone(bundle, f'Model file missing: {recommendations.MODEL_PATH}')
        self.assertEqual(bundle['dishes'], ['Kebab', 'Daily Bowl', 'Burrito', 'Quesadilla'])   # demo menu mains

    def test_new_customer_gets_a_profile_based_recommendation(self):
        self.register('student', 20)
        name, reason, response = self.recommendation()
        self.assertEqual((name, reason), ('Kebab', 'profile'))      # the trained tree: students -> Kebab
        self.assertContains(response, 'Recommended for you')
        self.assertContains(response, 'Based on your profile')
        mains = dict(response.context['sections'])['Main']
        self.assertEqual(mains[0].name, 'Kebab')                     # moved to the top of the mains

    def test_profile_prediction_follows_the_model(self):
        self.register('full_time', 30)
        self.assertEqual(self.recommendation()[:2], ('Burrito', 'profile'))   # full-time -> Burrito

    def test_predicted_dish_not_on_menu_gives_no_recommendation(self):
        # The model says Daily Bowl for retired customers, but this test menu has no Daily Bowl.
        self.register('retired', 70)
        self.assertEqual(self.recommendation()[:2], (None, None))

    def test_two_orders_still_use_the_profile(self):
        self.register('student', 20)
        self.burrito(); self.burrito()
        self.assertEqual(self.recommendation()[:2], ('Kebab', 'profile'))

    def test_three_orders_switch_to_order_history(self):
        self.register('student', 20)
        self.burrito(); self.burrito(); self.rice_bowl()
        name, reason, response = self.recommendation()
        self.assertEqual((name, reason), ('Burrito', 'history'))
        self.assertContains(response, 'Based on your past orders')

    def test_history_counts_quantities(self):
        self.register('student', 20)
        self.burrito(); self.burrito(); self.rice_bowl(quantity=3)
        self.assertEqual(self.recommendation()[:2], ('Rice Bowl', 'history'))

    def test_history_tie_goes_to_most_recent(self):
        self.register('student', 20)
        self.burrito(); self.rice_bowl(); self.kebab()
        self.assertEqual(self.recommendation()[:2], ('Kebab', 'history'))

    def test_cancelled_orders_do_not_count(self):
        self.register('student', 20)
        self.burrito(); self.burrito(); self.burrito(status='cancelled')
        self.assertEqual(self.recommendation()[:2], ('Kebab', 'profile'))   # history would say Burrito

    def test_sides_and_drinks_are_not_recommended_from_history(self):
        self.register('student', 20)
        for _ in range(3):
            self.order(4, {}, quantity=2)          # fries only
        self.assertEqual(self.recommendation()[:2], ('Kebab', 'profile'))

    def test_sold_out_dish_is_not_recommended(self):
        self.register('student', 20)
        Dish.objects.filter(name='Kebab').update(is_available=False)
        self.assertEqual(self.recommendation()[:2], (None, None))

    def test_guests_get_no_recommendation(self):
        name, reason, response = self.recommendation()
        self.assertIsNone(name)
        self.assertNotContains(response, 'Recommended for you')

    def test_staff_get_no_recommendation(self):
        from django.contrib.auth.models import User
        staff = User.objects.create_user('staff1', password='Staff#2026', is_staff=True)
        self.client.force_login(staff)
        self.assertEqual(self.recommendation()[:2], (None, None))

    def test_missing_model_means_no_profile_recommendation_but_history_still_works(self):
        self.register('student', 20)
        with mock.patch.object(recommendations, '_bundle', None), \
                mock.patch.object(recommendations, '_load_failed', True):
            self.assertEqual(self.recommendation()[:2], (None, None))
            self.burrito(); self.burrito(); self.burrito()
            self.assertEqual(self.recommendation()[:2], ('Burrito', 'history'))

    def test_features_match_the_notebook(self):
        row = recommendations.build_features(30, 'full_time', ['student', 'full_time', 'retired'])
        self.assertEqual(row, {'age': 30, 'emp_student': 0, 'emp_full_time': 1, 'emp_retired': 0})


class OrderTrackingTests(TestCase):
    """SF-10: the tracking page follows the status staff set in the order queue."""

    fixtures = ["menu"]

    def setUp(self):
        self.client.post(reverse('guest_start'), {'phone': '91234567'})
        self.client.post(reverse('customise', args=[1]), {'Wrap': 'Flour', 'Protein': 'Chicken', 'Fillings': ['Beans', 'Cheese']})
        self.client.post(reverse('update_quantity', args=[0]), {'action': 'increase'})
        self.client.post(reverse('payment'))
        self.order = Order.objects.get()
        self.url = reverse('order_tracking', args=[self.order.pk])

    def staff_client(self):
        from django.contrib.auth.models import User
        staff = User.objects.create_user('staff1', password='Staff#2026', is_staff=True)
        client = self.client_class()
        client.force_login(staff)
        return client

    def current_step(self, response):
        return [s['label'] for s in response.context['steps'] if s['state'] == 'current']

    def test_shows_order_number_estimate_and_items(self):
        response = self.client.get(self.url)
        self.assertContains(response, f'#{self.order.order_number}')
        self.assertContains(response, 'Estimated ready at')
        self.assertContains(response, '2 &times; Burrito')
        self.assertContains(response, 'Fillings: Beans, Cheese')
        self.assertEqual(self.current_step(response), ['Received'])

    def test_page_refreshes_every_30_seconds_while_active(self):
        self.assertContains(self.client.get(self.url), '<meta http-equiv="refresh" content="30">')

    def test_staff_progress_in_the_queue_shows_on_the_tracking_page(self):
        staff = self.staff_client()
        advance = reverse('adminpanel:advance_order', args=[self.order.pk])
        expected = ['Being prepared', 'Ready for pickup', 'Collected']
        for label in expected:
            staff.post(advance)
            self.assertEqual(self.current_step(self.client.get(self.url)), [label])
        response = self.client.get(self.url)
        self.assertContains(response, 'Collected. Enjoy your meal!')
        self.assertNotContains(response, 'http-equiv="refresh"')     # stops refreshing once collected

    def test_ready_message_shows_order_number(self):
        Order.objects.filter(pk=self.order.pk).update(status='ready')
        response = self.client.get(self.url)
        self.assertContains(response, 'Your order is ready! Show <strong>#001</strong> at the counter.')
        steps = {s['label']: s['state'] for s in response.context['steps']}
        self.assertEqual(steps, {'Received': 'done', 'Being prepared': 'done',
                                 'Ready for pickup': 'current', 'Collected': 'upcoming'})

    def test_cancelled_order(self):
        Order.objects.filter(pk=self.order.pk).update(status='cancelled')
        response = self.client.get(self.url)
        self.assertContains(response, 'This order was cancelled.')
        self.assertNotContains(response, 'http-equiv="refresh"')

    def test_other_people_cannot_track_your_order(self):
        other = self.client_class()
        self.assertRedirects(other.get(self.url), reverse('menu'))

    def test_confirmation_page_links_to_tracking(self):
        self.assertContains(self.client.get(reverse('order_confirmation', args=[self.order.pk])), self.url)

    def test_my_orders_shows_track_button_for_current_orders_only(self):
        self.client.post(reverse('accounts:register'), {
            'nickname': 'Jia', 'age': 21, 'employment_status': 'student', 'username': 'jia',
            'password1': 'Burrito-Lover-26', 'password2': 'Burrito-Lover-26'})
        self.client.post(reverse('customise', args=[2]), {'Bread': 'Pita', 'Meat': 'Chicken'})
        self.client.post(reverse('payment'))
        mine = Order.objects.latest('pk')
        track_url = reverse('order_tracking', args=[mine.pk])
        self.assertContains(self.client.get(reverse('order_history')), track_url)
        Order.objects.filter(pk=mine.pk).update(status='collected')
        self.assertNotContains(self.client.get(reverse('order_history')), track_url)
        self.assertEqual(self.client.get(track_url).status_code, 200)    # still viewable by its owner


class ReviewTests(TestCase):
    """SF-14: rate a collected order 1-5 stars with a comment, once per order."""

    fixtures = ["menu"]

    def setUp(self):
        self.client.post(reverse('guest_start'), {'phone': '91234567'})
        self.client.post(reverse('customise', args=[2]), {'Bread': 'Pita', 'Meat': 'Chicken'})
        self.client.post(reverse('payment'))
        self.order = Order.objects.get()
        self.url = reverse('review_order', args=[self.order.pk])

    def collect(self):
        Order.objects.filter(pk=self.order.pk).update(status='collected')

    def test_not_available_before_the_order_is_collected(self):
        for status in ('received', 'preparing', 'ready'):
            Order.objects.filter(pk=self.order.pk).update(status=status)
            self.assertRedirects(self.client.get(self.url), reverse('order_tracking', args=[self.order.pk]))
        self.client.post(self.url, {'rating': 5})
        self.assertEqual(Review.objects.count(), 0)

    def test_tracking_page_offers_review_once_collected(self):
        tracking = reverse('order_tracking', args=[self.order.pk])
        self.assertNotContains(self.client.get(tracking), 'Rate your order')
        self.collect()
        self.assertContains(self.client.get(tracking), 'Rate your order')

    def test_submit_rating_and_comment(self):
        self.collect()
        page = self.client.get(self.url)
        self.assertContains(page, 'How was your order?')
        self.assertContains(page, 'id="star-5"')
        response = self.client.post(self.url, {'rating': 4, 'comment': '  Tasty, a bit slow.  '})
        self.assertRedirects(response, self.url, fetch_redirect_response=False)
        review = Review.objects.get(order=self.order)
        self.assertEqual((review.rating, review.comment), (4, 'Tasty, a bit slow.'))
        page = self.client.get(self.url)
        self.assertContains(page, 'Thank you for your review!')
        self.assertContains(page, '\u2605\u2605\u2605\u2605\u2606')
        self.assertContains(page, 'Tasty, a bit slow.')

    def test_comment_is_optional(self):
        self.collect()
        self.client.post(self.url, {'rating': 5})
        self.assertEqual(Review.objects.get().comment, '')

    def test_rating_is_required_and_must_be_1_to_5(self):
        self.collect()
        self.assertContains(self.client.post(self.url, {'comment': 'Nice'}), 'Please choose a rating from 1 to 5 stars.')
        for bad in (0, 6, 'abc'):
            self.assertEqual(self.client.post(self.url, {'rating': bad}).status_code, 200)
        self.assertEqual(Review.objects.count(), 0)

    def test_only_one_review_per_order(self):
        self.collect()
        self.client.post(self.url, {'rating': 2, 'comment': 'Cold'})
        self.client.post(self.url, {'rating': 5, 'comment': 'Changed my mind'})
        self.assertEqual(Review.objects.count(), 1)
        self.assertEqual(Review.objects.get().rating, 2)

    def test_other_people_cannot_review_your_order(self):
        self.collect()
        other = self.client_class()
        self.assertRedirects(other.post(self.url, {'rating': 1}), reverse('menu'))
        self.assertEqual(Review.objects.count(), 0)

    def test_my_orders_shows_review_button_then_stars(self):
        self.client.post(reverse('accounts:register'), {
            'nickname': 'Jia', 'age': 21, 'employment_status': 'student', 'username': 'jia',
            'password1': 'Burrito-Lover-26', 'password2': 'Burrito-Lover-26'})
        self.client.post(reverse('customise', args=[2]), {'Bread': 'Pita', 'Meat': 'Chicken'})
        self.client.post(reverse('payment'))
        mine = Order.objects.latest('pk')
        Order.objects.filter(pk=mine.pk).update(status='collected')
        history = self.client.get(reverse('order_history'))
        self.assertContains(history, 'Leave a review')
        self.client.post(reverse('review_order', args=[mine.pk]), {'rating': 3})
        history = self.client.get(reverse('order_history'))
        self.assertNotContains(history, 'Leave a review')
        self.assertContains(history, '\u2605\u2605\u2605\u2606\u2606')


class SupportRequestTests(TestCase):
    """SF-15: report a problem with a collected order and see whether it's pending or resolved."""

    fixtures = ["menu"]

    def setUp(self):
        self.client.post(reverse('guest_start'), {'phone': '91234567'})
        self.client.post(reverse('customise', args=[1]), {'Wrap': 'Flour', 'Protein': 'Chicken'})
        self.client.post(reverse('customise', args=[6]), {})                       # iced lemon tea
        self.client.post(reverse('payment'))
        self.order = Order.objects.get()
        self.burrito = self.order.items.get(dish_name='Burrito')
        self.report_url = reverse('report_problem', args=[self.order.pk])
        self.list_url = reverse('support_requests', args=[self.order.pk])

    def collect(self):
        Order.objects.filter(pk=self.order.pk).update(status='collected')

    def report(self, **data):
        base = {'category': 'missing_item', 'item': str(self.burrito.pk), 'description': 'No burrito in the bag.'}
        base.update(data)
        return self.client.post(self.report_url, base)

    def test_only_after_the_order_is_collected(self):
        for status in ('received', 'preparing', 'ready', 'cancelled'):
            Order.objects.filter(pk=self.order.pk).update(status=status)
            self.assertRedirects(self.client.get(self.report_url), reverse('order_tracking', args=[self.order.pk]))
        self.report()
        self.assertEqual(SupportRequest.objects.count(), 0)

    def test_tracking_page_shows_report_button_once_collected(self):
        tracking = reverse('order_tracking', args=[self.order.pk])
        self.assertNotContains(self.client.get(tracking), 'Report a problem')
        self.collect()
        self.assertContains(self.client.get(tracking), self.report_url)

    def test_form_offers_categories_and_the_orders_items(self):
        self.collect()
        page = self.client.get(self.report_url)
        for label in ('Missing item', 'Wrong item', 'Quality problem', 'Other'):
            self.assertContains(page, label)
        self.assertContains(page, 'The whole order')
        self.assertContains(page, '1 \u00d7 Burrito')
        self.assertContains(page, '1 \u00d7 Iced Lemon Tea')

    def test_submit_a_problem_about_one_item(self):
        self.collect()
        response = self.report(category='wrong_item', description='  Got beef instead of chicken.  ')
        self.assertRedirects(response, self.list_url, fetch_redirect_response=False)
        support = SupportRequest.objects.get()
        self.assertEqual((support.category, support.item, support.description, support.status),
                         ('wrong_item', self.burrito, 'Got beef instead of chicken.', 'pending'))
        page = self.client.get(self.list_url)
        self.assertContains(page, 'Thanks for letting us know')
        self.assertContains(page, 'Wrong item')
        self.assertContains(page, 'Pending')
        self.assertContains(page, '1 &times; Burrito')

    def test_whole_order_option(self):
        self.collect()
        self.report(category='quality', item='whole', description='Everything was cold.')
        self.assertIsNone(SupportRequest.objects.get().item)
        self.assertContains(self.client.get(self.list_url), 'The whole order')

    def test_other_needs_a_short_description(self):
        self.collect()
        response = self.report(category='other', other_detail='')
        self.assertContains(response, 'Please give a short description of the problem.')
        self.report(category='other', other_detail='Packaging leaked')
        support = SupportRequest.objects.get()
        self.assertEqual(support.category_label, 'Other: Packaging leaked')

    def test_short_description_is_ignored_for_other_categories(self):
        self.collect()
        self.report(category='quality', other_detail='should not be kept')
        self.assertEqual(SupportRequest.objects.get().other_detail, '')

    def test_category_item_and_description_are_required(self):
        self.collect()
        response = self.client.post(self.report_url, {})
        for message in ('Please choose what kind of problem it is.', 'Please choose an item',
                        'Please describe what went wrong.'):
            self.assertContains(response, message)
        self.assertEqual(SupportRequest.objects.count(), 0)

    def test_item_must_belong_to_this_order(self):
        self.collect()
        self.client.post(reverse('customise', args=[2]), {'Bread': 'Pita', 'Meat': 'Chicken'})
        self.client.post(reverse('payment'))
        other_item = Order.objects.latest('pk').items.get()
        self.report(item=str(other_item.pk))
        self.assertEqual(SupportRequest.objects.count(), 0)

    def test_resolved_request_shows_status_and_staff_reply(self):
        self.collect()
        self.report()
        support = SupportRequest.objects.get()
        support.status = 'resolved'
        support.staff_reply = 'Sorry! We have refunded the burrito.'
        support.resolution = 'refund'
        support.save(update_fields=['status', 'staff_reply', 'resolution'])   # how a staff view might save it
        support.refresh_from_db()
        self.assertIsNotNone(support.resolved_at)
        page = self.client.get(self.list_url)
        self.assertContains(page, 'Resolved')
        self.assertContains(page, 'Sorry! We have refunded the burrito.')
        self.assertContains(page, 'Refund')

    def test_several_requests_per_order(self):
        self.collect()
        self.report()
        self.report(category='quality', item='whole', description='Cold.')
        self.assertEqual(self.order.support_requests.count(), 2)

    def test_other_people_cannot_report_or_see_requests(self):
        self.collect()
        self.report()
        other = self.client_class()
        self.assertRedirects(other.get(self.list_url), reverse('menu'))
        self.assertRedirects(other.post(self.report_url, {'category': 'quality', 'item': 'whole',
                                                         'description': 'x'}), reverse('menu'))
        self.assertEqual(SupportRequest.objects.count(), 1)


class StockDeductionTests(TestCase):
    """Paying for an order takes its ingredients off the admin panel's stock."""

    fixtures = ["menu"]

    def setUp(self):
        self.client.post(reverse('guest_start'), {'phone': '91234567'})
        self.tortilla = Ingredient.objects.create(name='Tortilla', unit='pcs', stock_quantity=10)
        self.chicken = Ingredient.objects.create(name='Chicken', unit='g', stock_quantity=1000)
        DishIngredient.objects.create(dish_id=1, ingredient=self.tortilla, quantity=1)      # 1 per burrito
        self.chicken_option = Option.objects.get(group__dish_id=1, group__name='Protein', name='Chicken')
        OptionIngredient.objects.create(option=self.chicken_option, ingredient=self.chicken, quantity=100)

    def stock(self, ingredient):
        ingredient.refresh_from_db()
        return ingredient.stock_quantity

    def add_burrito(self, chicken_portions=1, quantity=1):
        wrap = Option.objects.get(group__dish_id=1, group__name='Wrap', name='Flour')
        self.client.post(reverse('customise', args=[1]), {
            f'opt-{wrap.pk}': 1,
            f'opt-{self.chicken_option.pk}': chicken_portions,
        })
        for _ in range(quantity - 1):
            self.client.post(reverse('update_quantity', args=[0]), {'action': 'increase'})

    def test_paying_deducts_dish_and_option_ingredients(self):
        self.add_burrito(quantity=2)
        self.client.post(reverse('payment'))
        self.assertEqual(self.stock(self.tortilla), Decimal('8'))      # 10 - 2 burritos
        self.assertEqual(self.stock(self.chicken), Decimal('800'))     # 1000 - 2 x 100 g

    def test_extra_portions_deduct_more(self):
        self.add_burrito(chicken_portions=2)
        self.client.post(reverse('payment'))
        self.assertEqual(self.stock(self.chicken), Decimal('800'))     # 2 portions x 100 g

    def test_deduction_is_recorded_against_the_order(self):
        self.add_burrito()
        self.client.post(reverse('payment'))
        order = Order.objects.get()
        reasons = set(StockMovement.objects.filter(order_id=order.pk).values_list('reason', flat=True))
        self.assertEqual(reasons, {StockMovement.ORDER})

    def test_nothing_deducted_until_payment(self):
        self.add_burrito()
        self.client.get(reverse('payment'))
        self.assertEqual(self.stock(self.chicken), Decimal('1000'))

    def test_using_the_last_chicken_marks_it_sold_out(self):
        self.chicken.stock_quantity = 100
        self.chicken.save()
        self.add_burrito()
        self.client.post(reverse('payment'))
        self.chicken_option.refresh_from_db()
        self.assertFalse(self.chicken_option.is_available)

    def test_dishes_without_recipes_still_order_fine(self):
        self.client.post(reverse('customise', args=[6]), {})                # Iced Lemon Tea, no recipe
        self.assertRedirects(self.client.post(reverse('payment')),
                             reverse('order_confirmation', args=[Order.objects.get().pk]))


class CancelOrderTests(TestCase):
    """SF-17: cancel an order before the kitchen starts it; refund and restock."""

    fixtures = ["menu"]

    def setUp(self):
        self.client.post(reverse('guest_start'), {'phone': '91234567'})
        self.chicken = Ingredient.objects.create(name='Chicken', unit='g', stock_quantity=1000)
        option = Option.objects.get(group__dish_id=1, group__name='Protein', name='Chicken')
        OptionIngredient.objects.create(option=option, ingredient=self.chicken, quantity=100)
        self.client.post(reverse('customise', args=[1]), {'Wrap': 'Flour', 'Protein': 'Chicken'})
        self.client.post(reverse('payment'))
        self.order = Order.objects.get()
        self.url = reverse('cancel_order', args=[self.order.pk])

    def chicken_stock(self):
        self.chicken.refresh_from_db()
        return self.chicken.stock_quantity

    def test_confirmation_page_shows_refund(self):
        response = self.client.get(self.url)
        self.assertContains(response, 'Cancel this order?')
        self.assertContains(response, f'${self.order.total}')
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, 'received')     # GET changes nothing

    def test_cancel_refunds_and_restores_stock(self):
        self.assertEqual(self.chicken_stock(), Decimal('900'))
        response = self.client.post(self.url)
        self.assertRedirects(response, reverse('order_tracking', args=[self.order.pk]),
                             fetch_redirect_response=False)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, 'cancelled')
        self.assertEqual(self.order.payment_status, 'refunded')
        self.assertEqual(self.chicken_stock(), Decimal('1000'))
        page = self.client.get(response.url)
        self.assertContains(page, 'has been cancelled')
        self.assertNotContains(page, 'Cancel order</a>')

    def test_cannot_cancel_once_kitchen_started(self):
        self.order.status = 'preparing'
        self.order.save()
        response = self.client.post(self.url)
        self.assertRedirects(response, reverse('order_tracking', args=[self.order.pk]),
                             fetch_redirect_response=False)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, 'preparing')
        self.assertEqual(self.order.payment_status, 'paid')
        self.assertEqual(self.chicken_stock(), Decimal('900'))

    def test_cancelling_twice_restores_stock_once(self):
        self.client.post(self.url)
        self.client.post(self.url)
        self.assertEqual(self.chicken_stock(), Decimal('1000'))

    def test_button_shows_only_while_received(self):
        tracking = reverse('order_tracking', args=[self.order.pk])
        self.assertContains(self.client.get(tracking), 'Cancel order</a>')
        self.order.status = 'preparing'
        self.order.save()
        self.assertNotContains(self.client.get(tracking), 'Cancel order</a>')

    def test_other_browser_cannot_cancel(self):
        other = self.client_class()
        self.assertRedirects(other.post(self.url), reverse('menu'))
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, 'received')

    def test_logged_in_customer_can_cancel_from_history(self):
        from django.contrib.auth.models import User
        user = User.objects.create_user('jia21', password='Burrito-Lover-2026')
        Customer.objects.create(user=user, nickname='Jia', age=21, employment_status='student')
        self.order.customer = user.customer
        self.order.save()
        client = self.client_class()
        client.force_login(user)
        self.assertContains(client.get(reverse('order_history')), f'href="{self.url}"')
        client.post(self.url)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, 'cancelled')


class AddonSuggestionTests(TestCase):
    """SF-13: 'Add to your meal' uses M2 (menu.ml.suggest_addons) on the cart and checkout pages."""

    fixtures = ["menu"]

    def setUp(self):
        self.client.post(reverse('guest_start'), {'phone': '91234567'})
        self.client.post(reverse('customise', args=[2]), {'Bread': 'Pita', 'Meat': 'Chicken'})   # 1 kebab

    @mock.patch('orders.views.suggest_addons', return_value=['Fries', 'Iced Lemon Tea'])
    def test_cart_shows_m2_suggestions(self, suggest):
        response = self.client.get(reverse('cart'))
        suggest.assert_called_once_with(['Kebab'], limit=3)
        self.assertContains(response, 'Add to your meal')
        self.assertEqual([a['dish'].name for a in response.context['addons']], ['Fries', 'Iced Lemon Tea'])

    @mock.patch('orders.views.suggest_addons', return_value=['Fries'])
    def test_checkout_shows_suggestions_at_the_bottom(self, _):
        response = self.client.get(reverse('checkout'))
        html = response.content.decode()
        self.assertIn('Add to your meal', html)
        self.assertLess(html.index('Continue to payment'), html.index('Add to your meal'))

    def test_empty_cart_shows_no_suggestions(self):
        self.client.post(reverse('remove_cart_item', args=[0]))
        response = self.client.get(reverse('cart'))
        self.assertNotContains(response, 'Add to your meal')

    def test_real_m2_suggests_sides_or_drinks_not_in_cart(self):
        names = [a['dish'].name for a in self.client.get(reverse('cart')).context['addons']]
        self.assertTrue(1 <= len(names) <= 3)
        self.assertTrue(set(names) <= {'Fries', 'Nachos', 'Iced Lemon Tea', 'Bottled Water'})

    def test_add_button_puts_item_in_cart_and_returns(self):
        response = self.client.post(reverse('add_addon', args=[4]), {'next': reverse('checkout')})
        self.assertRedirects(response, reverse('checkout'), fetch_redirect_response=False)
        cart = self.client.session['cart']
        self.assertEqual([(i['name'], i['quantity'], i['price']) for i in cart][-1], ('Fries', 1, '3.00'))

    def test_adding_twice_increases_quantity(self):
        self.client.post(reverse('add_addon', args=[4]), {'next': reverse('cart')})
        self.client.post(reverse('add_addon', args=[4]), {'next': reverse('cart')})
        fries = [i for i in self.client.session['cart'] if i['name'] == 'Fries']
        self.assertEqual(len(fries), 1)
        self.assertEqual(fries[0]['quantity'], 2)

    def test_unsafe_next_goes_back_to_cart(self):
        response = self.client.post(reverse('add_addon', args=[4]), {'next': 'https://evil.example.com/'})
        self.assertRedirects(response, reverse('cart'), fetch_redirect_response=False)

    def test_sold_out_addon_is_refused(self):
        Dish.objects.filter(pk=4).update(is_available=False)
        self.client.post(reverse('add_addon', args=[4]), {'next': reverse('cart')})
        self.assertNotIn('Fries', [i['name'] for i in self.client.session['cart']])

    def test_main_with_required_choices_goes_to_customise(self):
        response = self.client.post(reverse('add_addon', args=[1]), {'next': reverse('cart')})
        self.assertRedirects(response, reverse('customise', args=[1]), fetch_redirect_response=False)

    @mock.patch('orders.views.suggest_addons', return_value=[])
    def test_no_suggestions_hides_section(self, _):
        self.assertNotContains(self.client.get(reverse('cart')), 'Add to your meal')


class RetrainModelsTests(TestCase):
    """Manager 'Models' page: retrain M3 and M1 from real orders, or go back to the originals."""

    fixtures = ["menu"]

    def setUp(self):
        import tempfile
        from pathlib import Path
        from django.contrib.auth.models import User
        tmp = Path(tempfile.mkdtemp())
        # Never touch the real model files during tests.
        for module, name in [(ml, 'm3.joblib'), (recommendations, 'm1.joblib')]:
            patcher = mock.patch.object(module, 'RETRAINED_PATH', tmp / name)
            patcher.start()
            self.addCleanup(patcher.stop)
            module.reload_model()
            self.addCleanup(module.reload_model)
        self.manager = User.objects.create_user('boss', password='Boss#2026', is_staff=True)
        self.client.force_login(self.manager)
        self.url = reverse('adminpanel:ml_models')

    def make_orders(self, count, dish=(1, 'Burrito'), customer=None, ready_after=8):
        from datetime import timedelta
        from django.utils import timezone
        from .models import OrderItem
        start = timezone.now() - timedelta(days=2)
        for i in range(count):
            placed = start + timedelta(minutes=20 * i)
            order = Order.objects.create(customer=customer, total=Decimal('7.50'), estimated_wait_minutes=5,
                                         pickup_asap=True, status='collected')
            Order.objects.filter(pk=order.pk).update(
                placed_at=placed, actual_ready_at=placed + timedelta(minutes=ready_after + i % 3))
            OrderItem.objects.create(order=order, dish_id=dish[0], dish_name=dish[1],
                                     price_at_order=Decimal('7.50'), quantity=1)

    def make_customer(self, username, age, status):
        from django.contrib.auth.models import User
        user = User.objects.create_user(username, password='Pass#2026word')
        return Customer.objects.create(user=user, nickname=username, age=age, employment_status=status)

    def test_page_shows_original_models_and_counts(self):
        self.make_orders(3)
        response = self.client.get(self.url)
        self.assertContains(response, 'original model from the notebook', count=2)
        self.assertEqual([c['usable'] for c in response.context['cards']], [3, 0])

    def test_kitchen_staff_cannot_open_page(self):
        from django.contrib.auth.models import Group
        self.manager.groups.add(Group.objects.create(name='Kitchen'))
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_not_enough_orders_is_refused(self):
        self.make_orders(5)
        response = self.client.post(self.url, {'model': 'm3', 'action': 'retrain'}, follow=True)
        self.assertContains(response, 'Not enough completed orders yet: 5 of 30')
        self.assertFalse(ml.RETRAINED_PATH.exists())

    def test_retrain_m3_saves_and_is_used(self):
        self.make_orders(40)
        response = self.client.post(self.url, {'model': 'm3', 'action': 'retrain'}, follow=True)
        self.assertContains(response, 'retrained on 40 real orders')
        self.assertTrue(ml.RETRAINED_PATH.exists())
        self.assertEqual(ml.active_path(), ml.RETRAINED_PATH)
        minutes = ml.predict_ready_minutes([2], 0)
        self.assertTrue(7 <= minutes <= 11)          # learnt the real 8-10 minute orders

    def test_cancelled_and_scheduled_orders_are_not_used(self):
        from . import retrain
        self.make_orders(3)
        Order.objects.filter(pk=Order.objects.first().pk).update(status='cancelled')
        Order.objects.filter(pk=Order.objects.last().pk).update(pickup_asap=False)
        self.assertEqual(len(retrain.m3_training_rows()), 1)

    def test_queue_is_rebuilt_from_order_times(self):
        from datetime import timedelta
        from . import retrain
        self.make_orders(2, ready_after=30)        # first order still cooking when the second is placed
        rows = retrain.m3_training_rows()
        self.assertEqual(sorted(rows['orders_in_queue']), [0, 1])

    def test_retrain_m1_learns_current_menu(self):
        student = self.make_customer('stu', 20, 'student')
        worker = self.make_customer('work', 40, 'full_time')
        self.make_orders(20, dish=(2, 'Kebab'), customer=student)
        self.make_orders(20, dish=(3, 'Rice Bowl'), customer=worker)
        response = self.client.post(self.url, {'model': 'm1', 'action': 'retrain'}, follow=True)
        self.assertContains(response, 'retrained on 40 ordered mains')
        self.assertEqual(recommendations.predict_from_profile(student), 'Kebab')
        self.assertEqual(recommendations.predict_from_profile(worker), 'Rice Bowl')

    def test_m1_needs_two_different_dishes(self):
        student = self.make_customer('stu', 20, 'student')
        self.make_orders(35, dish=(2, 'Kebab'), customer=student)
        response = self.client.post(self.url, {'model': 'm1', 'action': 'retrain'}, follow=True)
        self.assertContains(response, 'only ordered one main')

    def test_m1_ignores_guests_and_dishes_no_longer_on_menu(self):
        from . import retrain
        customer = self.make_customer('stu', 20, 'student')
        self.make_orders(2, dish=(2, 'Kebab'), customer=customer)
        self.make_orders(2, dish=(2, 'Kebab'))                          # guests
        self.make_orders(2, dish=(99, 'Old Special'), customer=customer)  # not on the menu
        self.assertEqual(len(retrain.m1_training_rows()), 2)

    def test_go_back_to_original(self):
        self.make_orders(40)
        self.client.post(self.url, {'model': 'm3', 'action': 'retrain'})
        self.client.post(self.url, {'model': 'm3', 'action': 'reset'})
        self.assertFalse(ml.RETRAINED_PATH.exists())
        self.assertEqual(ml.active_path(), ml.MODEL_PATH)
