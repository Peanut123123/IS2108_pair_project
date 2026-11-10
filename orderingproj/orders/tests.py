from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from accounts.models import Customer
from .models import Order


class EditCartTests(TestCase):
    """SF-04: change quantity, edit options, remove at quantity 0."""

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
        self.assertContains(response, 'value="Flour" checked')
        self.assertContains(response, 'value="Chicken" checked')
        self.assertContains(response, 'Save changes')

    def test_edit_saves_new_choices_and_keeps_quantity(self):
        self.add_burrito()
        self.client.post(reverse('update_quantity', args=[0]), {'action': 'increase'})
        self.client.post(reverse('edit_cart_item', args=[0]),
                         {'Wrap': 'Wholewheat', 'Protein': 'Beef', 'Sauce': ['Garlic', 'Chilli']})
        item = self.cart()[0]
        self.assertEqual(item['quantity'], 2)
        self.assertEqual(item['choices'], [
            {'group': 'Wrap', 'picked': ['Wholewheat']},
            {'group': 'Protein', 'picked': ['Beef']},
            {'group': 'Sauce', 'picked': ['Garlic', 'Chilli']},
        ])

    def test_edit_respects_pick_limit(self):
        self.add_burrito()
        response = self.client.post(reverse('edit_cart_item', args=[0]),
                                    {'Wrap': ['Flour', 'Wholewheat']})
        self.assertContains(response, 'You can only pick up to 1 for Wrap.')
        self.assertEqual(self.cart()[0]['choices'][0]['picked'], ['Flour'])

    def test_checkout_leaves_out_zero_quantity_items(self):
        self.client.post(reverse('guest_start'), {'phone': '91234567'})
        self.add_burrito()
        self.client.post(reverse('customise', args=[2]), {'Bread': 'Pita'})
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

    def setUp(self):
        # Most tests order as a guest, which needs a mobile number first.
        self.client.post(reverse('guest_start'), {'phone': '91234567'})

    def fill_cart(self):
        self.client.post(reverse('customise', args=[1]),
                         {'Wrap': 'Flour', 'Protein': 'Chicken', 'Fillings': ['Beans', 'Cheese']})
        self.client.post(reverse('update_quantity', args=[0]), {'action': 'increase'})  # 2 burritos
        self.client.post(reverse('customise', args=[2]), {'Bread': 'Pita'})            # 1 kebab

    def pay(self):
        return self.client.post(reverse('payment'))

    def test_checkout_links_to_payment_page(self):
        self.fill_cart()
        response = self.client.get(reverse('checkout'))
        self.assertContains(response, reverse('payment'))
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

    def test_confirmation_shows_number_and_wait(self):
        self.fill_cart()
        response = self.client.get(self.pay().url)
        self.assertContains(response, '001')
        self.assertContains(response, 'Estimated wait: <strong>~14 min</strong>')  # 12 + 2 extra items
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

    def test_wait_grows_with_orders_in_queue(self):
        for _ in range(3):
            self.client.post(reverse('customise', args=[2]), {'Bread': 'Pita'})
            self.pay()
        waits = list(Order.objects.values_list('estimated_wait_minutes', flat=True))
        self.assertEqual(waits, [5, 7, 9])  # kebab 5 min, +2 per order ahead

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
        self.client.post(reverse('customise', args=[2]), {'Bread': 'Pita'})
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

    def register(self, client, username):
        client.post(reverse('accounts:register'), {
            'nickname': username.title(), 'age': 21, 'employment_status': 'student',
            'username': username, 'password1': 'Burrito-Lover-26', 'password2': 'Burrito-Lover-26'})

    def place_order(self, client, dish_id=2, data=None, quantity=1):
        client.post(reverse('customise', args=[dish_id]), data or {'Bread': 'Pita'})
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
        self.place_order(self.client, 1, {'Wrap': 'Flour', 'Fillings': ['Beans', 'Cheese']}, quantity=2)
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
            {'group': 'Wrap', 'picked': ['Flour']},
            {'group': 'Protein', 'picked': ['Beef']},
            {'group': 'Fillings', 'picked': ['Beans', 'Cheese']},
        ])
        cart_page = self.client.get(reverse('cart'))
        self.assertContains(cart_page, f'from order #{order.order_number} to your cart')
        self.assertEqual(cart_page.context['total'], '17.00')

    def test_order_again_adds_to_whats_already_in_the_cart(self):
        order = self.place_order(self.client)
        self.client.post(reverse('customise', args=[3]), {'Base': 'White Rice'})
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
