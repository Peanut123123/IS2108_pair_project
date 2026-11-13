from datetime import timedelta
from django.utils import timezone

from django.test import TestCase
from django.urls import reverse
from django.contrib.auth import get_user_model
from accounts.models import Customer
from orders.models import Order

# Create your tests here.
class StaffAccessTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.staff = User.objects.create_user("staff1", password="Staff#2026", is_staff=True)
        self.customer = User.objects.create_user("cust1", password="Cust#2026")

    def test_anonymous_redirected_to_staff_login(self):
        r = self.client.get(reverse("adminpanel:dashboard"))
        self.assertRedirects(r, f"{reverse('adminpanel:login')}?next={reverse('adminpanel:dashboard')}")

    def test_customer_cannot_log_in(self):
        r = self.client.post(reverse("adminpanel:login"), {"username": "cust1", "password": "Cust#2026"})
        self.assertEqual(r.status_code, 200)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_customer_blocked_from_dashboard(self):
        self.client.force_login(self.customer)
        r = self.client.get(reverse("adminpanel:dashboard"))
        self.assertEqual(r.status_code, 302)

    def test_staff_can_log_in_and_view_dashboard(self):
        r = self.client.post(reverse("adminpanel:login"), {"username": "staff1", "password": "Staff#2026"})
        self.assertRedirects(r, reverse("adminpanel:dashboard"))

class OrderQueueTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.staff = User.objects.create_user("staff1", password="Staff#2026", is_staff=True)
        self.customer = User.objects.create_user("cust1", password="Cust#2026")
        self.order = Order.objects.create(total="8.50", estimated_wait_minutes=10)

    def test_customer_blocked(self):
        self.client.force_login(self.customer)
        self.assertEqual(self.client.get(reverse("adminpanel:queue")).status_code, 302)
        r = self.client.post(reverse("adminpanel:advance_order", args=[self.order.pk]))
        self.assertEqual(r.status_code, 302)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, "received")

    def test_collected_orders_not_in_queue(self):
        Order.objects.create(total="5.00", estimated_wait_minutes=5, status="collected")
        self.client.force_login(self.staff)
        r = self.client.get(reverse("adminpanel:queue"))
        total = len(r.context["now_orders"]) + len(r.context["upcoming_orders"])
        self.assertEqual(total, 1)

    def test_advance_walks_through_statuses(self):
        self.client.force_login(self.staff)
        url = reverse("adminpanel:advance_order", args=[self.order.pk])
        for expected in ["preparing", "ready", "collected"]:
            self.client.post(url)
            self.order.refresh_from_db()
            self.assertEqual(self.order.status, expected)

    def test_collected_order_stays_collected(self):
        self.order.status = "collected"
        self.order.save()
        self.client.force_login(self.staff)
        self.client.post(reverse("adminpanel:advance_order", args=[self.order.pk]))
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, "collected")

    def test_advance_rejects_get(self):
        self.client.force_login(self.staff)
        r = self.client.get(reverse("adminpanel:advance_order", args=[self.order.pk]))
        self.assertEqual(r.status_code, 405)

    def test_future_kitchen_start_goes_to_upcoming(self):
        Order.objects.create(total="5.00", estimated_wait_minutes=5,
                            kitchen_start_at=timezone.now() + timedelta(minutes=30))
        self.client.force_login(self.staff)
        r = self.client.get(reverse("adminpanel:queue"))
        self.assertEqual(len(r.context["upcoming_orders"]), 1)
        self.assertEqual(len(r.context["now_orders"]), 1)

    def test_past_kitchen_start_goes_to_now(self):
        Order.objects.create(total="5.00", estimated_wait_minutes=5,
                            kitchen_start_at=timezone.now() - timedelta(minutes=10))
        self.client.force_login(self.staff)
        r = self.client.get(reverse("adminpanel:queue"))
        self.assertEqual(len(r.context["now_orders"]), 2)
        self.assertEqual(len(r.context["upcoming_orders"]), 0)

    def test_overdue_unready_order_is_late(self):
        self.order.pickup_time = timezone.now() - timedelta(minutes=5)
        self.order.save()
        self.client.force_login(self.staff)
        r = self.client.get(reverse("adminpanel:queue"))
        self.assertTrue(r.context["now_orders"][0].is_late)

    def test_overdue_ready_order_is_not_late(self):
        self.order.pickup_time = timezone.now() - timedelta(minutes=5)
        self.order.status = "ready"
        self.order.save()
        self.client.force_login(self.staff)
        r = self.client.get(reverse("adminpanel:queue"))
        self.assertFalse(r.context["now_orders"][0].is_late)

    def test_actual_ready_at_set_when_marked_ready(self):
        self.client.force_login(self.staff)
        url = reverse("adminpanel:advance_order", args=[self.order.pk])
        self.client.post(url)
        self.order.refresh_from_db()
        self.assertIsNone(self.order.actual_ready_at)
        self.client.post(url)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, "ready")
        self.assertIsNotNone(self.order.actual_ready_at)

class CustomerRecordTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.staff = User.objects.create_user("staff2", password="Staff#2026", is_staff=True)
        self.shopper = User.objects.create_user("shopper", password="Shop#2026")
        self.alice = Customer.objects.create(
            user=User.objects.create_user("alice", password="Alice#2026"),
            nickname="Alice", age=20, employment_status="student",
        )
        self.bob = Customer.objects.create(
            user=User.objects.create_user("bob", password="Bob#20266"),
            nickname="Bob", age=30, employment_status="full_time",
        )
        Order.objects.create(customer=self.alice, total="9.50", estimated_wait_minutes=10)

    def test_staff_sees_list_with_order_count(self):
        self.client.force_login(self.staff)
        r = self.client.get(reverse("adminpanel:customer_list"))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Alice")
        self.assertEqual(r.context["customers"].get(pk=self.alice.pk).order_count, 1)

    def test_non_staff_redirected(self):
        self.client.force_login(self.shopper)
        r = self.client.get(reverse("adminpanel:customer_list"))
        self.assertEqual(r.status_code, 302)

    def test_search_filters_by_nickname(self):
        self.client.force_login(self.staff)
        r = self.client.get(reverse("adminpanel:customer_list"), {"q": "ali"})
        self.assertContains(r, "Alice")
        self.assertNotContains(r, "Bob")

    def test_detail_shows_order_history(self):
        self.client.force_login(self.staff)
        r = self.client.get(reverse("adminpanel:customer_detail", args=[self.alice.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "9.50")

    def test_staff_can_deactivate_and_reactivate(self):
        self.client.force_login(self.staff)
        url = reverse("adminpanel:customer_toggle_active", args=[self.alice.pk])
        r = self.client.post(url)
        self.assertRedirects(r, reverse("adminpanel:customer_detail", args=[self.alice.pk]))
        self.alice.user.refresh_from_db()
        self.assertFalse(self.alice.user.is_active)
        self.client.post(url)
        self.alice.user.refresh_from_db()
        self.assertTrue(self.alice.user.is_active)

    def test_deactivated_customer_cannot_log_in(self):
        self.client.force_login(self.staff)
        self.client.post(reverse("adminpanel:customer_toggle_active", args=[self.alice.pk]))
        self.client.logout()
        self.assertFalse(self.client.login(username="alice", password="Alice#2026"))

    def test_toggle_rejects_get(self):
        self.client.force_login(self.staff)
        r = self.client.get(reverse("adminpanel:customer_toggle_active", args=[self.alice.pk]))
        self.assertEqual(r.status_code, 405)

    def test_non_staff_cannot_toggle(self):
        self.client.force_login(self.shopper)
        r = self.client.post(reverse("adminpanel:customer_toggle_active", args=[self.alice.pk]))
        self.assertEqual(r.status_code, 302)
        self.alice.user.refresh_from_db()
        self.assertTrue(self.alice.user.is_active)