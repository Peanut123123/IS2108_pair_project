from django.utils import timezone

from django.shortcuts import render, get_object_or_404, redirect
from django.contrib.auth.decorators import user_passes_test
from django.views.decorators.http import require_POST
from django.contrib.auth.views import LoginView, LogoutView
from django.urls import reverse_lazy
from django.contrib import messages
from .forms import StaffLoginForm, OpeningHoursFormSet
from .models import OpeningHours, WEEKDAYS
from orders.models import Order
from django.db.models import Count, Q
from accounts.models import Customer

# Create your views here.
staff_required = user_passes_test(
    lambda u: u.is_staff,
    login_url='adminpanel:login',
)

class StaffLoginView(LoginView):
    template_name = 'adminpanel/login.html'
    authentication_form = StaffLoginForm
    next_page = reverse_lazy('adminpanel:dashboard')

class StaffLogoutView(LogoutView):
    next_page = reverse_lazy('adminpanel:login')

@staff_required
def dashboard(request):
    return render(request, 'adminpanel/dashboard.html')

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

@staff_required
def customer_list(request):
    q = request.GET.get("q", "").strip()
    customers = Customer.objects.select_related("user").annotate(order_count=Count("orders"))
    if q:
        customers = customers.filter(
            Q(nickname__icontains=q) | Q(user__username__icontains=q)
        )
    customers = customers.order_by("-created_at")
    return render(request, "adminpanel/customer_list.html", {"customers": customers, "q": q})


@staff_required
def customer_detail(request, pk):
    customer = get_object_or_404(Customer.objects.select_related("user"), pk=pk)
    orders = customer.orders.order_by("-placed_at")
    return render(request, "adminpanel/customer_detail.html", {"customer": customer, "orders": orders})

@staff_required
@require_POST
def customer_toggle_active(request, pk):
    customer = get_object_or_404(Customer.objects.select_related("user"), pk=pk)
    customer.user.is_active = not customer.user.is_active
    customer.user.save(update_fields=["is_active"])
    return redirect("adminpanel:customer_detail", pk=customer.pk)


@staff_required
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
