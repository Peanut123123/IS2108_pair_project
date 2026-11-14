from datetime import timedelta
from decimal import Decimal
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

    def test_deactivated_staff_is_told_so(self):
        self.staff.is_active = False
        self.staff.save()
        r = self.client.post(reverse("adminpanel:login"), {"username": "staff1", "password": "Staff#2026"})
        self.assertContains(r, "This account has been deactivated")
        r = self.client.post(reverse("adminpanel:login"), {"username": "staff1", "password": "wrong"})
        self.assertNotContains(r, "deactivated")

    def test_review_page_has_no_hide_button(self):
        from orders.models import Review
        self.client.force_login(self.staff)
        order = Order.objects.create(total="9.00", estimated_wait_minutes=10, status="collected")
        Review.objects.create(order=order, rating=4, comment="Nice")
        r = self.client.get(reverse("adminpanel:review_list"))
        self.assertContains(r, "Nice")
        self.assertNotContains(r, "Hide")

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

class OpeningHoursTests(TestCase):
    """AD-13: opening hours and is_pickup_slot_available."""

    # 16 Nov 2026 is a Monday.
    def at(self, hour, minute=0, day=16):
        from datetime import datetime
        return timezone.make_aware(datetime(2026, 11, day, hour, minute))

    def test_default_hours_are_11_to_9_every_day(self):
        from adminpanel.models import OpeningHours
        self.assertEqual(OpeningHours.objects.count(), 7)

    def test_slot_inside_hours_is_available(self):
        from adminpanel.services import is_pickup_slot_available
        self.assertTrue(is_pickup_slot_available(self.at(12, 30)))

    def test_open_and_close_times_are_both_allowed(self):
        from adminpanel.services import is_pickup_slot_available
        self.assertTrue(is_pickup_slot_available(self.at(11, 0)))
        self.assertTrue(is_pickup_slot_available(self.at(21, 0)))

    def test_slot_before_opening_or_after_closing_is_not_available(self):
        from adminpanel.services import is_pickup_slot_available
        self.assertFalse(is_pickup_slot_available(self.at(10, 45)))
        self.assertFalse(is_pickup_slot_available(self.at(21, 15)))

    def test_closed_day_is_not_available(self):
        from adminpanel.models import OpeningHours
        from adminpanel.services import is_pickup_slot_available
        OpeningHours.objects.filter(weekday=0).update(is_closed=True)
        self.assertFalse(is_pickup_slot_available(self.at(12)))
        self.assertTrue(is_pickup_slot_available(self.at(12, day=17)))  # Tuesday still open

    def test_changed_hours_are_used(self):
        from adminpanel.models import OpeningHours
        from datetime import time
        from adminpanel.services import is_pickup_slot_available
        OpeningHours.objects.filter(weekday=0).update(open_time=time(9, 0), close_time=time(14, 0))
        self.assertTrue(is_pickup_slot_available(self.at(9, 30)))
        self.assertFalse(is_pickup_slot_available(self.at(15)))

    def test_missing_row_falls_back_to_default_hours(self):
        from adminpanel.models import OpeningHours
        from adminpanel.services import is_pickup_slot_available
        OpeningHours.objects.all().delete()
        self.assertTrue(is_pickup_slot_available(self.at(12)))
        self.assertFalse(is_pickup_slot_available(self.at(22)))

    def test_naive_datetime_is_treated_as_local_time(self):
        from datetime import datetime
        from adminpanel.services import is_pickup_slot_available
        self.assertTrue(is_pickup_slot_available(datetime(2026, 11, 16, 12, 0)))

    def test_next_opening_is_later_today_tomorrow_or_after_a_closed_day(self):
        from adminpanel.models import OpeningHours
        from adminpanel.services import next_opening
        self.assertEqual(next_opening(self.at(9, 30)), self.at(11, 0))              # before opening
        self.assertEqual(next_opening(self.at(12, 0)), self.at(11, 0, day=17))      # while open: tomorrow
        self.assertEqual(next_opening(self.at(22, 0)), self.at(11, 0, day=17))
        OpeningHours.objects.filter(weekday=1).update(is_closed=True)               # Tuesday closed
        self.assertEqual(next_opening(self.at(22, 0)), self.at(11, 0, day=18))
        OpeningHours.objects.update(is_closed=True)
        self.assertIsNone(next_opening(self.at(12, 0)))

    def test_hours_page_requires_staff(self):
        User = get_user_model()
        User.objects.create_user("cust2", password="Cust#2026")
        self.client.login(username="cust2", password="Cust#2026")
        r = self.client.get(reverse("adminpanel:opening_hours"))
        self.assertEqual(r.status_code, 302)

    def test_staff_can_save_hours(self):
        from adminpanel.models import OpeningHours
        User = get_user_model()
        User.objects.create_user("staff2", password="Staff#2026", is_staff=True)
        self.client.login(username="staff2", password="Staff#2026")
        r = self.client.get(reverse("adminpanel:opening_hours"))
        self.assertEqual(r.status_code, 200)
        data = {}
        data.update({
            "form-TOTAL_FORMS": "7", "form-INITIAL_FORMS": "7",
            "form-MIN_NUM_FORMS": "0", "form-MAX_NUM_FORMS": "1000",
        })
        for i, row in enumerate(OpeningHours.objects.all()):
            data[f"form-{i}-id"] = str(row.pk)
            data[f"form-{i}-open_time"] = "10:00"
            data[f"form-{i}-close_time"] = "20:00"
        r = self.client.post(reverse("adminpanel:opening_hours"), data)
        self.assertRedirects(r, reverse("adminpanel:opening_hours"))
        self.assertTrue(all(h.close_time.hour == 20 for h in OpeningHours.objects.all()))

    def test_close_must_be_after_open(self):
        from adminpanel.models import OpeningHours
        User = get_user_model()
        User.objects.create_user("staff3", password="Staff#2026", is_staff=True)
        self.client.login(username="staff3", password="Staff#2026")
        self.client.get(reverse("adminpanel:opening_hours"))
        data = {"form-TOTAL_FORMS": "7", "form-INITIAL_FORMS": "7",
                "form-MIN_NUM_FORMS": "0", "form-MAX_NUM_FORMS": "1000"}
        for i, row in enumerate(OpeningHours.objects.all()):
            data[f"form-{i}-id"] = str(row.pk)
            data[f"form-{i}-open_time"] = "20:00"
            data[f"form-{i}-close_time"] = "10:00"
        r = self.client.post(reverse("adminpanel:opening_hours"), data)
        self.assertEqual(r.status_code, 200)
        self.assertTrue(OpeningHours.objects.filter(close_time__hour=21).exists())

class QueuePortionDisplayTests(TestCase):
    """The kitchen queue shows ×N for extra option portions."""

    def setUp(self):
        from orders.models import OrderItem, OrderItemChoice
        User = get_user_model()
        self.staff = User.objects.create_user("staff_p", password="Staff#2026", is_staff=True)
        order = Order.objects.create(total="9.00", estimated_wait_minutes=10)
        item = OrderItem.objects.create(
            order=order, dish_id=1, dish_name="Rice Bowl", price_at_order="9.00", quantity=1)
        OrderItemChoice.objects.create(item=item, group_name="Protein", option_name="Chicken", quantity=2)
        OrderItemChoice.objects.create(item=item, group_name="Sauce", option_name="Mayo", quantity=1)

    def test_extra_portions_show_multiplier(self):
        self.client.force_login(self.staff)
        r = self.client.get(reverse("adminpanel:queue"))
        self.assertContains(r, "Protein: Chicken ×2")

    def test_single_portion_has_no_multiplier(self):
        self.client.force_login(self.staff)
        r = self.client.get(reverse("adminpanel:queue"))
        self.assertContains(r, "Sauce: Mayo")
        self.assertNotContains(r, "Mayo ×1")

class ReviewSupportAdminTests(TestCase):
    """AD-10: review moderation and support replies."""

    def setUp(self):
        from orders.models import Review, SupportRequest
        User = get_user_model()
        self.staff = User.objects.create_user("staff_r", password="Staff#2026", is_staff=True)
        self.customer = User.objects.create_user("cust_r", password="Cust#2026")
        self.order = Order.objects.create(total="9.00", estimated_wait_minutes=10, status="collected")
        self.review = Review.objects.create(order=self.order, rating=2, comment="Cold food")
        self.sr = SupportRequest.objects.create(
            order=self.order, category="missing_item", description="No drink")

    def test_pages_require_staff(self):
        self.client.force_login(self.customer)
        for name, args in [("review_list", []), ("support_list", []),
                           ("support_detail", [self.sr.pk])]:
            r = self.client.get(reverse(f"adminpanel:{name}", args=args))
            self.assertEqual(r.status_code, 302, name)

    def test_support_list_defaults_to_pending(self):
        self.client.force_login(self.staff)
        r = self.client.get(reverse("adminpanel:support_list"))
        self.assertContains(r, "Missing item")

    def test_reply_resolves_request(self):
        self.client.force_login(self.staff)
        r = self.client.post(reverse("adminpanel:support_detail", args=[self.sr.pk]),
                             {"staff_reply": "Sorry, refunded.", "resolution": "refund"})
        self.assertRedirects(r, reverse("adminpanel:support_list"))
        self.sr.refresh_from_db()
        self.assertEqual(self.sr.status, "resolved")
        self.assertEqual(self.sr.resolution, "refund")
        self.assertEqual(self.sr.staff_reply, "Sorry, refunded.")
        self.assertIsNotNone(self.sr.resolved_at)

    def test_reply_needs_text_and_resolution(self):
        self.client.force_login(self.staff)
        r = self.client.post(reverse("adminpanel:support_detail", args=[self.sr.pk]),
                             {"staff_reply": "", "resolution": ""})
        self.assertEqual(r.status_code, 200)
        self.sr.refresh_from_db()
        self.assertEqual(self.sr.status, "pending")

    def test_resolved_request_is_locked(self):
        self.client.force_login(self.staff)
        url = reverse("adminpanel:support_detail", args=[self.sr.pk])
        self.client.post(url, {"staff_reply": "First reply", "resolution": "replacement"})
        self.client.post(url, {"staff_reply": "Changed", "resolution": "refund"})
        self.sr.refresh_from_db()
        self.assertEqual(self.sr.staff_reply, "First reply")
        self.assertEqual(self.sr.resolution, "replacement")

class OrderAdminTests(TestCase):
    """AD-07: view, cancel and refund orders."""

    def setUp(self):
        User = get_user_model()
        self.staff = User.objects.create_user("staff_o", password="Staff#2026", is_staff=True)
        self.customer = User.objects.create_user("cust_o", password="Cust#2026")

    def make_order(self, status="received", payment="paid"):
        return Order.objects.create(total="9.00", estimated_wait_minutes=10,
                                    status=status, payment_status=payment)

    def test_pages_require_staff(self):
        order = self.make_order()
        self.client.force_login(self.customer)
        for name in ("order_list", "order_detail", "order_cancel", "order_refund"):
            args = [] if name == "order_list" else [order.pk]
            r = self.client.get(reverse(f"adminpanel:{name}", args=args))
            self.assertEqual(r.status_code, 302, name)

    def test_list_and_detail_show_order(self):
        order = self.make_order()
        self.client.force_login(self.staff)
        self.assertContains(self.client.get(reverse("adminpanel:order_list")), f"#{order.order_number}")
        self.assertContains(self.client.get(reverse("adminpanel:order_detail", args=[order.pk])),
                            "Cancel order and refund")

    def test_list_filters_by_status(self):
        self.make_order(status="received")
        done = self.make_order(status="collected")
        self.client.force_login(self.staff)
        r = self.client.get(reverse("adminpanel:order_list") + "?status=collected")
        self.assertContains(r, f"#{done.order_number}")
        self.assertEqual(len(r.context["orders"]), 1)

    def test_cancel_received_order_restores_stock(self):
        from unittest.mock import patch
        order = self.make_order(status="received")
        self.client.force_login(self.staff)
        with patch("adminpanel.views.restore_stock") as restore:
            self.client.post(reverse("adminpanel:order_cancel", args=[order.pk]))
        order.refresh_from_db()
        self.assertEqual(order.status, "cancelled")
        self.assertEqual(order.payment_status, "refunded")
        restore.assert_called_once()

    def test_cancel_preparing_order_does_not_restore_stock(self):
        from unittest.mock import patch
        order = self.make_order(status="preparing")
        self.client.force_login(self.staff)
        with patch("adminpanel.views.restore_stock") as restore:
            self.client.post(reverse("adminpanel:order_cancel", args=[order.pk]))
        order.refresh_from_db()
        self.assertEqual(order.status, "cancelled")
        restore.assert_not_called()

    def test_cannot_cancel_collected_order(self):
        order = self.make_order(status="collected")
        self.client.force_login(self.staff)
        self.client.post(reverse("adminpanel:order_cancel", args=[order.pk]))
        order.refresh_from_db()
        self.assertEqual(order.status, "collected")
        self.assertEqual(order.payment_status, "paid")

    def test_refund_collected_order(self):
        order = self.make_order(status="collected")
        self.client.force_login(self.staff)
        self.client.post(reverse("adminpanel:order_refund", args=[order.pk]))
        order.refresh_from_db()
        self.assertEqual(order.status, "collected")
        self.assertEqual(order.payment_status, "refunded")

    def test_cannot_refund_order_still_in_queue(self):
        order = self.make_order(status="preparing")
        self.client.force_login(self.staff)
        self.client.post(reverse("adminpanel:order_refund", args=[order.pk]))
        order.refresh_from_db()
        self.assertEqual(order.payment_status, "paid")

    def test_cancel_rejects_get(self):
        order = self.make_order()
        self.client.force_login(self.staff)
        r = self.client.get(reverse("adminpanel:order_cancel", args=[order.pk]))
        self.assertEqual(r.status_code, 405)

class PredictionAccuracyTests(TestCase):
    """AD-11: M3 estimated wait vs actual ready time."""

    def setUp(self):
        User = get_user_model()
        self.staff = User.objects.create_user("staff_a", password="Staff#2026", is_staff=True)
        self.customer = User.objects.create_user("cust_a", password="Cust#2026")
        self.base = timezone.now() - timedelta(hours=1)

    def ready_order(self, predicted, actual_minutes, asap=True):
        order = Order.objects.create(total="9.00", estimated_wait_minutes=predicted, pickup_asap=asap)
        Order.objects.filter(pk=order.pk).update(
            placed_at=self.base, actual_ready_at=self.base + timedelta(minutes=actual_minutes))
        return order

    def test_requires_staff(self):
        self.client.force_login(self.customer)
        r = self.client.get(reverse("adminpanel:prediction_accuracy"))
        self.assertEqual(r.status_code, 302)

    def test_empty_state(self):
        self.client.force_login(self.staff)
        r = self.client.get(reverse("adminpanel:prediction_accuracy"))
        self.assertEqual(r.status_code, 200)
        self.assertIsNone(r.context["summary"])
        self.assertContains(r, "nothing to measure")

    def test_summary_numbers(self):
        self.ready_order(predicted=10, actual_minutes=14)   # error +4
        self.ready_order(predicted=12, actual_minutes=10)   # error -2
        self.client.force_login(self.staff)
        r = self.client.get(reverse("adminpanel:prediction_accuracy"))
        summary = r.context["summary"]
        self.assertEqual(summary["count"], 2)
        self.assertEqual(summary["mae"], 3.0)    # (4 + 2) / 2
        self.assertEqual(summary["bias"], 1.0)   # (4 - 2) / 2

    def test_orders_not_ready_are_excluded(self):
        self.ready_order(predicted=10, actual_minutes=12)
        Order.objects.create(total="9.00", estimated_wait_minutes=10)   # never marked ready
        self.client.force_login(self.staff)
        r = self.client.get(reverse("adminpanel:prediction_accuracy"))
        self.assertEqual(r.context["summary"]["count"], 1)

    def test_scheduled_orders_are_excluded(self):
        self.ready_order(predicted=10, actual_minutes=12)
        self.ready_order(predicted=10, actual_minutes=90, asap=False)
        self.client.force_login(self.staff)
        r = self.client.get(reverse("adminpanel:prediction_accuracy"))
        self.assertEqual(r.context["summary"]["count"], 1)

class SalesReportTests(TestCase):
    """AD-09: sales report."""

    def setUp(self):
        User = get_user_model()
        self.staff = User.objects.create_user("staff_s", password="Staff#2026", is_staff=True)
        self.customer = User.objects.create_user("cust_s", password="Cust#2026")

    def make(self, when, total, status="collected", payment="paid", items=()):
        from datetime import datetime
        from orders.models import OrderItem
        order = Order.objects.create(total=total, estimated_wait_minutes=10,
                                     status=status, payment_status=payment)
        Order.objects.filter(pk=order.pk).update(placed_at=timezone.make_aware(datetime(*when)))
        for name, price, qty in items:
            OrderItem.objects.create(order=order, dish_id=1, dish_name=name,
                                     price_at_order=price, quantity=qty)
        return order

    def get(self, start, end):
        self.client.force_login(self.staff)
        return self.client.get(reverse("adminpanel:sales_report"), {"start": start, "end": end})

    def test_requires_staff(self):
        self.client.force_login(self.customer)
        r = self.client.get(reverse("adminpanel:sales_report"))
        self.assertEqual(r.status_code, 302)

    def test_default_range_loads(self):
        self.client.force_login(self.staff)
        r = self.client.get(reverse("adminpanel:sales_report"))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "No orders in this date range")

    def test_totals_and_average(self):
        self.make((2026, 11, 10, 12, 0), "10.00")
        self.make((2026, 11, 10, 18, 0), "20.00")
        report = self.get("2026-11-10", "2026-11-11").context["report"]
        self.assertEqual(report["count"], 2)
        self.assertEqual(report["revenue"], Decimal("30.00"))
        self.assertEqual(report["average"], Decimal("15.00"))

    def test_cancelled_and_refunded_orders_are_excluded(self):
        self.make((2026, 11, 10, 12, 0), "10.00")
        self.make((2026, 11, 10, 13, 0), "50.00", status="cancelled", payment="refunded")
        self.make((2026, 11, 10, 14, 0), "40.00", status="collected", payment="refunded")
        report = self.get("2026-11-10", "2026-11-10").context["report"]
        self.assertEqual(report["count"], 1)
        self.assertEqual(report["revenue"], Decimal("10.00"))

    def test_date_boundaries_use_local_days(self):
        self.make((2026, 11, 11, 23, 30), "10.00")   # last evening of the range: included
        self.make((2026, 11, 12, 0, 30), "20.00")    # just after midnight: excluded
        self.make((2026, 11, 9, 23, 30), "30.00")    # before the range: excluded
        report = self.get("2026-11-10", "2026-11-11").context["report"]
        self.assertEqual(report["count"], 1)
        self.assertEqual(report["revenue"], Decimal("10.00"))

    def test_days_include_zero_days(self):
        from datetime import date
        self.make((2026, 11, 10, 12, 0), "10.00")
        report = self.get("2026-11-10", "2026-11-12").context["report"]
        self.assertEqual([d["date"] for d in report["days"]],
                         [date(2026, 11, 10), date(2026, 11, 11), date(2026, 11, 12)])
        self.assertEqual([d["orders"] for d in report["days"]], [1, 0, 0])

    def test_top_dishes_are_totalled_and_sorted(self):
        self.make((2026, 11, 10, 12, 0), "13.00", items=[("Kebab", "5.00", 2), ("Fries", "3.00", 1)])
        self.make((2026, 11, 10, 13, 0), "5.00", items=[("Kebab", "5.00", 1)])
        top = list(self.get("2026-11-10", "2026-11-10").context["report"]["top_dishes"])
        self.assertEqual(top[0]["dish_name"], "Kebab")
        self.assertEqual(top[0]["sold"], 3)
        self.assertEqual(top[0]["item_revenue"], Decimal("15.00"))
        self.assertEqual(top[1]["dish_name"], "Fries")

    def test_bad_ranges_show_an_error(self):
        r = self.get("2026-11-12", "2026-11-10")
        self.assertIsNone(r.context["report"])
        self.assertContains(r, "on or before")
        r = self.get("2024-01-01", "2026-01-01")
        self.assertIsNone(r.context["report"])


class StaffRolesTests(TestCase):
    """AD-12: manager and kitchen roles."""

    def setUp(self):
        from django.contrib.auth.models import Group
        User = get_user_model()
        self.kitchen_group, _ = Group.objects.get_or_create(name="Kitchen")
        self.manager = User.objects.create_user("mgr", password="Staff#2026", is_staff=True)
        self.kitchen = User.objects.create_user("cook", password="Staff#2026", is_staff=True)
        self.kitchen.groups.add(self.kitchen_group)
        self.customer = User.objects.create_user("cust_m", password="Cust#2026")

    def test_kitchen_can_use_queue_but_not_manager_pages(self):
        self.client.force_login(self.kitchen)
        self.assertEqual(self.client.get(reverse("adminpanel:dashboard")).status_code, 200)
        self.assertEqual(self.client.get(reverse("adminpanel:queue")).status_code, 200)
        for name in ("order_list", "customer_list", "sales_report", "review_list",
                     "support_list", "opening_hours", "staff_list", "prediction_accuracy"):
            r = self.client.get(reverse(f"adminpanel:{name}"))
            self.assertEqual(r.status_code, 403, name)
        self.assertEqual(self.client.get(reverse("menu:dish_list")).status_code, 403)
        self.assertEqual(self.client.get(reverse("inventory:ingredient_list")).status_code, 403)

    def test_kitchen_can_advance_an_order(self):
        order = Order.objects.create(total="5.00", estimated_wait_minutes=5)
        self.client.force_login(self.kitchen)
        self.client.post(reverse("adminpanel:advance_order", args=[order.pk]))
        order.refresh_from_db()
        self.assertEqual(order.status, "preparing")

    def test_manager_can_use_manager_pages(self):
        self.client.force_login(self.manager)
        for name in ("order_list", "customer_list", "sales_report", "staff_list"):
            self.assertEqual(self.client.get(reverse(f"adminpanel:{name}")).status_code, 200, name)
        self.assertEqual(self.client.get(reverse("menu:dish_list")).status_code, 200)

    def test_staff_without_a_group_count_as_manager(self):
        from adminpanel import roles
        self.assertTrue(roles.is_manager(self.manager))
        self.assertFalse(roles.is_manager(self.kitchen))

    def test_customer_and_anonymous_are_still_refused(self):
        self.assertEqual(self.client.get(reverse("adminpanel:staff_list")).status_code, 302)
        self.client.force_login(self.customer)
        self.assertEqual(self.client.get(reverse("adminpanel:staff_list")).status_code, 302)

    def test_dashboard_hides_manager_links_from_kitchen(self):
        self.client.force_login(self.kitchen)
        r = self.client.get(reverse("adminpanel:dashboard"))
        self.assertContains(r, "Order queue")
        self.assertNotContains(r, "Sales reports")

    def test_manager_can_create_staff_with_role(self):
        User = get_user_model()
        self.client.force_login(self.manager)
        r = self.client.post(reverse("adminpanel:staff_create"),
                             {"username": "newcook", "password": "Kitchen#2026!", "role": "kitchen"})
        self.assertRedirects(r, reverse("adminpanel:staff_list"))
        new = User.objects.get(username="newcook")
        self.assertTrue(new.is_staff)
        self.assertTrue(new.groups.filter(name="Kitchen").exists())

    def test_create_rejects_duplicate_username_and_weak_password(self):
        User = get_user_model()
        self.client.force_login(self.manager)
        r = self.client.post(reverse("adminpanel:staff_create"),
                             {"username": "COOK", "password": "Kitchen#2026!", "role": "kitchen"})
        self.assertEqual(r.status_code, 200)
        r = self.client.post(reverse("adminpanel:staff_create"),
                             {"username": "other", "password": "123", "role": "manager"})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(User.objects.filter(username="other").exists())

    def test_manager_can_change_role(self):
        self.client.force_login(self.manager)
        self.client.post(reverse("adminpanel:staff_set_role", args=[self.kitchen.pk]), {"role": "manager"})
        self.assertFalse(self.kitchen.groups.filter(name="Kitchen").exists())
        self.client.post(reverse("adminpanel:staff_set_role", args=[self.kitchen.pk]), {"role": "kitchen"})
        self.assertTrue(self.kitchen.groups.filter(name="Kitchen").exists())

    def test_cannot_change_own_role(self):
        self.client.force_login(self.manager)
        self.client.post(reverse("adminpanel:staff_set_role", args=[self.manager.pk]), {"role": "kitchen"})
        self.assertFalse(self.manager.groups.filter(name="Kitchen").exists())

    def test_cannot_demote_the_last_manager(self):
        User = get_user_model()
        other = User.objects.create_user("mgr2", password="Staff#2026", is_staff=True)
        self.client.force_login(other)
        # 'mgr' and 'mgr2' are managers; demote mgr, then try to demote mgr2's only peer.
        self.client.post(reverse("adminpanel:staff_set_role", args=[self.manager.pk]), {"role": "kitchen"})
        self.assertTrue(self.manager.groups.filter(name="Kitchen").exists())
        # other is now the last manager; a second manager-level user is needed to demote them,
        # so check the guard directly through the helper.
        from adminpanel.views import _would_remove_last_manager
        self.assertTrue(_would_remove_last_manager(other))

    def test_manager_can_deactivate_and_reactivate_staff(self):
        self.client.force_login(self.manager)
        url = reverse("adminpanel:staff_toggle_active", args=[self.kitchen.pk])
        self.client.post(url)
        self.kitchen.refresh_from_db()
        self.assertFalse(self.kitchen.is_active)
        self.client.post(url)
        self.kitchen.refresh_from_db()
        self.assertTrue(self.kitchen.is_active)

    def test_cannot_deactivate_self(self):
        self.client.force_login(self.manager)
        self.client.post(reverse("adminpanel:staff_toggle_active", args=[self.manager.pk]))
        self.manager.refresh_from_db()
        self.assertTrue(self.manager.is_active)

    def test_role_changes_reject_get(self):
        self.client.force_login(self.manager)
        r = self.client.get(reverse("adminpanel:staff_set_role", args=[self.kitchen.pk]))
        self.assertEqual(r.status_code, 405)



class ResetDataTests(TestCase):
    """Managers can wipe orders and put stock back to its starting levels."""

    fixtures = ["demo_data"]

    def setUp(self):
        from django.contrib.auth.models import Group
        from inventory.models import Ingredient
        from orders.models import Review
        User = get_user_model()
        self.manager = User.objects.create_user("boss", password="Boss#2026", is_staff=True)
        self.kitchen = User.objects.create_user("cook", password="Cook#2026", is_staff=True)
        self.kitchen.groups.add(Group.objects.get_or_create(name="Kitchen")[0])
        order = Order.objects.create(total="8.50", estimated_wait_minutes=10, status="collected")
        Review.objects.create(order=order, rating=5, comment="Great")
        self.ingredient = Ingredient.objects.get(name="Chicken (cooked)")
        self.start = self.ingredient.stock_quantity
        Ingredient.objects.filter(pk=self.ingredient.pk).update(stock_quantity=10)

    def reset(self, user, confirm="RESET"):
        self.client.login(username=user, password=dict(boss="Boss#2026", cook="Cook#2026")[user])
        return self.client.post(reverse("adminpanel:reset_data"), {"confirm": confirm}, follow=True)

    def test_manager_reset_clears_orders_reviews_and_restores_stock(self):
        from inventory.models import Ingredient, StockMovement
        from orders.models import Review
        response = self.reset("boss")
        self.assertContains(response, "Reset done: 1 order(s) deleted")
        self.assertEqual((Order.objects.count(), Review.objects.count()), (0, 0))
        self.ingredient.refresh_from_db()
        self.assertEqual(self.ingredient.stock_quantity, self.start)
        for ingredient in Ingredient.objects.all():
            self.assertEqual(ingredient.stock_quantity, sum(m.change for m in ingredient.movements.all()))
        self.assertEqual(StockMovement.objects.filter(ingredient=self.ingredient).count(), 1)

    def test_order_numbers_start_again_from_001_after_a_reset(self):
        Order.objects.create(total="5.00", estimated_wait_minutes=5)
        self.reset("boss")
        first = Order.objects.create(total="5.00", estimated_wait_minutes=5)
        self.assertEqual(first.order_number, "001")

    def test_ingredient_missing_from_the_start_data_goes_to_zero(self):
        from inventory.models import Ingredient
        Ingredient.objects.create(name="Pickles", unit="g", stock_quantity=50)
        self.reset("boss")
        pickles = Ingredient.objects.get(name="Pickles")
        self.assertEqual((pickles.stock_quantity, pickles.movements.count()), (0, 0))

    def test_wrong_or_missing_confirmation_changes_nothing(self):
        response = self.reset("boss", confirm="reset now")
        self.assertContains(response, "Nothing was changed")
        self.assertEqual(Order.objects.count(), 1)
        self.ingredient.refresh_from_db()
        self.assertEqual(self.ingredient.stock_quantity, 10)

    def test_kitchen_staff_cannot_reset(self):
        self.client.login(username="cook", password="Cook#2026")
        self.assertEqual(self.client.post(reverse("adminpanel:reset_data"), {"confirm": "RESET"}).status_code, 403)
        self.assertEqual(Order.objects.count(), 1)

    def test_customers_and_anonymous_visitors_cannot_reset(self):
        self.assertEqual(self.client.post(reverse("adminpanel:reset_data"), {"confirm": "RESET"}).status_code, 302)
        self.assertEqual(Order.objects.count(), 1)

    def test_reset_needs_a_post(self):
        self.client.login(username="boss", password="Boss#2026")
        self.assertEqual(self.client.get(reverse("adminpanel:reset_data")).status_code, 405)

    def test_missing_start_file_stops_before_deleting_anything(self):
        from pathlib import Path
        from unittest import mock
        with mock.patch("adminpanel.services.DEMO_DATA_PATH", Path("does_not_exist.json")):
            response = self.reset("boss")
        self.assertContains(response, "could not be read")
        self.assertEqual(Order.objects.count(), 1)

    def test_only_managers_see_the_button(self):
        self.client.login(username="boss", password="Boss#2026")
        self.assertContains(self.client.get(reverse("adminpanel:dashboard")), "Reset orders and stock")
        self.client.logout()
        self.client.login(username="cook", password="Cook#2026")
        self.assertNotContains(self.client.get(reverse("adminpanel:dashboard")), "Reset orders and stock")



class MainMenuLinkTests(TestCase):
    """Every admin page links back to the main menu."""

    def test_admin_pages_link_to_the_main_menu(self):
        User = get_user_model()
        User.objects.create_user("linker", password="Link#2026", is_staff=True)
        self.client.login(username="linker", password="Link#2026")
        for name in ("adminpanel:dashboard", "adminpanel:queue", "adminpanel:order_list"):
            page = self.client.get(reverse(name))
            self.assertContains(page, f'href="{reverse("main_menu")}"')
