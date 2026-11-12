from django.utils import timezone

from django.shortcuts import render, get_object_or_404, redirect
from django.contrib.auth.decorators import user_passes_test
from django.views.decorators.http import require_POST
from django.contrib.auth.views import LoginView, LogoutView
from django.urls import reverse_lazy
from .forms import StaffLoginForm
from orders.models import Order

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