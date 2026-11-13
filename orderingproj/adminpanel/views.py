from datetime import datetime, time, timedelta
from decimal import Decimal

from django.utils import timezone

from django.shortcuts import render, get_object_or_404, redirect
from django.contrib.auth.decorators import user_passes_test
from django.views.decorators.http import require_POST
from django.contrib.auth.views import LoginView, LogoutView
from django.urls import reverse_lazy
from django.contrib import messages
from .forms import StaffLoginForm, OpeningHoursFormSet, SupportReplyForm, DateRangeForm, StaffCreateForm
from .models import OpeningHours, WEEKDAYS
from orders.models import Order, OrderItem, Review, SupportRequest
from django.db import transaction
from django.db.models import Count, DecimalField, ExpressionWrapper, F, Q, Sum
from django.db.models.functions import TruncDate
from inventory.services import restore_stock
from accounts.models import Customer
from functools import wraps
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from . import roles
from .services import ResetError, reset_orders_and_stock

# Create your views here.
staff_required = user_passes_test(
    lambda u: u.is_staff,
    login_url='adminpanel:login',
)

def manager_required(view):
    """Staff only, and not a kitchen-only account (AD-12). Kitchen staff get a 403."""
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not roles.is_manager(request.user):
            raise PermissionDenied
        return view(request, *args, **kwargs)
    return staff_required(wrapper)


class StaffLoginView(LoginView):
    template_name = 'adminpanel/login.html'
    authentication_form = StaffLoginForm
    next_page = reverse_lazy('adminpanel:dashboard')

class StaffLogoutView(LogoutView):
    next_page = reverse_lazy('adminpanel:login')

@staff_required
def dashboard(request):
    pending_support = SupportRequest.objects.filter(status=SupportRequest.PENDING).count()
    return render(request, 'adminpanel/dashboard.html', {
        "pending_support": pending_support,
        "is_manager": roles.is_manager(request.user),
        "role_label": roles.role_label(request.user),
    })
    return render(request, 'adminpanel/dashboard.html')

@manager_required
@require_POST
def reset_data(request):
    """Managers only: delete all orders and put stock back to its starting levels."""
    if request.POST.get("confirm", "").strip() != "RESET":
        messages.error(request, "Type RESET in the box to confirm. Nothing was changed.")
        return redirect("adminpanel:dashboard")
    try:
        result = reset_orders_and_stock()
    except ResetError as error:
        messages.error(request, str(error))
    else:
        messages.success(request, f"Reset done: {result['orders']} order(s) deleted and stock set back to its starting levels.")
    return redirect("adminpanel:dashboard")


NEXT_STATUS = {
    "received": "preparing",
    "preparing": "ready",
    "ready": "collected",
}

NEXT_LABEL = {
    "received": "Start preparing",
    "preparing": "Mark ready",
    "ready": "Mark collected",
}

@staff_required
def order_queue(request):
    orders = (
        Order.objects.filter(status__in=Order.CURRENT_STATUSES)
        .prefetch_related("items__choices")
    )
    now = timezone.now()
    now_orders = []
    upcoming_orders = []
    for order in orders:
        order.next_label = NEXT_LABEL.get(order.status)
        order.is_late = (
                order.pickup_time is not None
                and order.pickup_time < now
                and order.status != "ready"
        )
        if order.kitchen_start_at is not None and order.kitchen_start_at > now:
            upcoming_orders.append(order)
        else:
            now_orders.append(order)
    return render(request, "adminpanel/queue.html", {"now_orders": now_orders, "upcoming_orders": upcoming_orders})

@staff_required
@require_POST
def advance_order(request, pk):
    order = get_object_or_404(Order, pk=pk)
    next_status = NEXT_STATUS.get(order.status)
    if next_status:
        order.status = next_status
        order.save(update_fields=["status"])
    return redirect("adminpanel:queue")

@manager_required
def customer_list(request):
    q = request.GET.get("q", "").strip()
    customers = Customer.objects.select_related("user").annotate(order_count=Count("orders"))
    if q:
        customers = customers.filter(
            Q(nickname__icontains=q) | Q(user__username__icontains=q)
        )
    customers = customers.order_by("-created_at")
    return render(request, "adminpanel/customer_list.html", {"customers": customers, "q": q})


@manager_required
def customer_detail(request, pk):
    customer = get_object_or_404(Customer.objects.select_related("user"), pk=pk)
    orders = customer.orders.order_by("-placed_at")
    return render(request, "adminpanel/customer_detail.html", {"customer": customer, "orders": orders})

@manager_required
@require_POST
def customer_toggle_active(request, pk):
    customer = get_object_or_404(Customer.objects.select_related("user"), pk=pk)
    customer.user.is_active = not customer.user.is_active
    customer.user.save(update_fields=["is_active"])
    return redirect("adminpanel:customer_detail", pk=customer.pk)


@manager_required
def opening_hours(request):
    # Make sure all seven weekdays have a row, so the form always shows a full week.
    for weekday, _ in WEEKDAYS:
        OpeningHours.objects.get_or_create(weekday=weekday)
    queryset = OpeningHours.objects.all()
    if request.method == "POST":
        formset = OpeningHoursFormSet(request.POST, queryset=queryset)
        if formset.is_valid():
            formset.save()
            messages.success(request, "Opening hours saved.")
            return redirect("adminpanel:opening_hours")
    else:
        formset = OpeningHoursFormSet(queryset=queryset)
    return render(request, "adminpanel/opening_hours.html", {"formset": formset})

@manager_required
def review_list(request):
    reviews = Review.objects.select_related("order")
    return render(request, "adminpanel/review_list.html", {"reviews": reviews})


@manager_required
@require_POST
def review_toggle_visible(request, pk):
    review = get_object_or_404(Review, pk=pk)
    review.is_visible = not review.is_visible
    review.save(update_fields=["is_visible"])
    return redirect("adminpanel:review_list")


@manager_required
def support_list(request):
    status = request.GET.get("status", "pending")
    support_requests = SupportRequest.objects.select_related("order", "item")
    if status in (SupportRequest.PENDING, SupportRequest.RESOLVED):
        support_requests = support_requests.filter(status=status)
    else:
        status = "all"
    return render(request, "adminpanel/support_list.html",
                  {"support_requests": support_requests, "status": status})


@manager_required
def support_detail(request, pk):
    sr = get_object_or_404(SupportRequest.objects.select_related("order", "item"), pk=pk)
    if sr.status == SupportRequest.RESOLVED:
        # Locked: a resolved request can be read but not changed.
        return render(request, "adminpanel/support_detail.html", {"sr": sr, "form": None})
    form = SupportReplyForm(request.POST or None, instance=sr)
    if request.method == "POST" and form.is_valid():
        sr = form.save(commit=False)
        sr.status = SupportRequest.RESOLVED
        sr.save()
        messages.success(request, "Reply sent and request resolved.")
        return redirect("adminpanel:support_list")
    return render(request, "adminpanel/support_detail.html", {"sr": sr, "form": form})


@manager_required
def order_list(request):
    status = request.GET.get("status", "all")
    orders = Order.objects.select_related("customer").order_by("-placed_at")
    if status in dict(Order.STATUS_CHOICES):
        orders = orders.filter(status=status)
    else:
        status = "all"
    return render(request, "adminpanel/order_list.html",
                  {"orders": orders, "status": status, "status_choices": Order.STATUS_CHOICES})


@manager_required
def order_detail(request, pk):
    order = get_object_or_404(
        Order.objects.select_related("customer").prefetch_related("items__choices", "support_requests"),
        pk=pk,
    )
    return render(request, "adminpanel/order_detail.html", {
        "order": order,
        "can_cancel": order.status in Order.CURRENT_STATUSES,
        "can_refund": order.status == "collected" and order.payment_status == "paid",
    })


@manager_required
@require_POST
def order_cancel(request, pk):
    """AD-07: staff cancel an order that is still in the queue and refund it (simulated)."""
    order = get_object_or_404(Order, pk=pk)
    previous = order.status
    with transaction.atomic():
        # Only cancel if the status has not changed since the page was loaded.
        changed = Order.objects.filter(pk=order.pk, status=previous, status__in=Order.CURRENT_STATUSES).update(
            status="cancelled", payment_status="refunded")
        # Nothing has been made yet for a 'received' order, so give the ingredients back.
        if changed and previous == "received":
            restore_stock(order)
    if changed:
        messages.success(request, f"Order #{order.order_number} cancelled and refunded.")
    else:
        messages.error(request, "This order can no longer be cancelled.")
    return redirect("adminpanel:order_detail", pk=order.pk)


@manager_required
@require_POST
def order_refund(request, pk):
    """AD-07: refund an order that was already collected (simulated). Status stays 'collected'."""
    order = get_object_or_404(Order, pk=pk)
    changed = Order.objects.filter(pk=order.pk, status="collected", payment_status="paid").update(
        payment_status="refunded")
    if changed:
        messages.success(request, f"Order #{order.order_number} refunded.")
    else:
        messages.error(request, "Only a collected, paid order can be refunded.")
    return redirect("adminpanel:order_detail", pk=order.pk)

@manager_required
def prediction_accuracy(request):
    """AD-11: compare M3's estimated wait with how long orders really took (ASAP orders only)."""
    orders = Order.objects.filter(actual_ready_at__isnull=False, pickup_asap=True).order_by("-placed_at")
    rows = []
    for order in orders:
        actual = order.actual_ready_minutes
        rows.append({
            "order": order,
            "predicted": order.estimated_wait_minutes,
            "actual": actual,
            "error": round(actual - order.estimated_wait_minutes, 1),  # positive = took longer than predicted
        })
    summary = None
    if rows:
        count = len(rows)
        summary = {
            "count": count,
            "mae": round(sum(abs(r["error"]) for r in rows) / count, 1),
            "bias": round(sum(r["error"] for r in rows) / count, 1),
        }
    return render(request, "adminpanel/prediction_accuracy.html", {"rows": rows, "summary": summary})

@manager_required
def sales_report(request):
    """AD-09: revenue, orders by day and top dishes for a date range (cancelled and refunded orders excluded)."""
    today = timezone.localdate()
    data = request.GET if "start" in request.GET else {"start": today - timedelta(days=6), "end": today}
    form = DateRangeForm(data)
    report = None
    if form.is_valid():
        start, end = form.cleaned_data["start"], form.cleaned_data["end"]
        # Whole local days: from midnight at the start to midnight after the end.
        begin = timezone.make_aware(datetime.combine(start, time.min))
        finish = timezone.make_aware(datetime.combine(end + timedelta(days=1), time.min))
        orders = (Order.objects.filter(placed_at__gte=begin, placed_at__lt=finish)
                  .exclude(status="cancelled").exclude(payment_status="refunded"))

        totals = orders.aggregate(revenue=Sum("total"), count=Count("id"))
        count = totals["count"]
        revenue = totals["revenue"] or Decimal("0")
        average = revenue / count if count else Decimal("0")

        # order_by("day") matters: Order has a default ordering that would otherwise break the grouping.
        per_day = {
            row["day"]: row
            for row in orders.annotate(day=TruncDate("placed_at")).values("day")
            .annotate(orders=Count("id"), revenue=Sum("total")).order_by("day")
        }
        days = []
        day = start
        while day <= end:
            row = per_day.get(day)
            days.append({
                "date": day,
                "orders": row["orders"] if row else 0,
                "revenue": row["revenue"] if row else Decimal("0"),
            })
            day += timedelta(days=1)

        line_revenue = ExpressionWrapper(
            F("price_at_order") * F("quantity"),
            output_field=DecimalField(max_digits=12, decimal_places=2))
        top_dishes = (OrderItem.objects.filter(order__in=orders)
                      .values("dish_name")
                      .annotate(sold=Sum("quantity"), item_revenue=Sum(line_revenue))
                      .order_by("-sold", "dish_name"))

        report = {"count": count, "revenue": revenue, "average": average,
                  "days": days, "top_dishes": top_dishes}
    return render(request, "adminpanel/sales_report.html", {"form": form, "report": report})


def _would_remove_last_manager(user):
    """True if this account is the only active manager left."""
    return roles.is_manager(user) and not roles.active_managers().exclude(pk=user.pk).exists()


@manager_required
def staff_list(request):
    User = get_user_model()
    rows = [
        {"user": u, "role": roles.role_of(u), "role_label": roles.role_label(u)}
        for u in User.objects.filter(is_staff=True).order_by("username")
    ]
    return render(request, "adminpanel/staff_list.html",
                  {"rows": rows, "role_choices": roles.ROLE_CHOICES})


@manager_required
def staff_create(request):
    form = StaffCreateForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        User = get_user_model()
        user = User.objects.create_user(
            form.cleaned_data["username"], password=form.cleaned_data["password"], is_staff=True)
        roles.set_role(user, form.cleaned_data["role"])
        messages.success(request, f"Staff account {user.username} created.")
        return redirect("adminpanel:staff_list")
    return render(request, "adminpanel/staff_create.html", {"form": form})


@manager_required
@require_POST
def staff_set_role(request, pk):
    user = get_object_or_404(get_user_model(), pk=pk, is_staff=True)
    role = request.POST.get("role")
    if role not in dict(roles.ROLE_CHOICES):
        messages.error(request, "Unknown role.")
    elif user == request.user:
        messages.error(request, "You can't change your own role.")
    elif role == roles.KITCHEN and _would_remove_last_manager(user):
        messages.error(request, "There must be at least one active manager.")
    else:
        roles.set_role(user, role)
        messages.success(request, f"{user.username} is now {dict(roles.ROLE_CHOICES)[role]}.")
    return redirect("adminpanel:staff_list")


@manager_required
@require_POST
def staff_toggle_active(request, pk):
    user = get_object_or_404(get_user_model(), pk=pk, is_staff=True)
    if user == request.user:
        messages.error(request, "You can't deactivate your own account.")
    elif user.is_active and _would_remove_last_manager(user):
        messages.error(request, "There must be at least one active manager.")
    else:
        user.is_active = not user.is_active
        user.save(update_fields=["is_active"])
        messages.success(request, f"{user.username} is now {'active' if user.is_active else 'deactivated'}.")
    return redirect("adminpanel:staff_list")
