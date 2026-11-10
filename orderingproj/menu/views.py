from django.shortcuts import render, get_object_or_404, redirect
from django.urls import reverse_lazy
from django.utils.decorators import method_decorator
from django.views.decorators.http import require_POST
from django.views.generic import CreateView, DeleteView, ListView, UpdateView

from adminpanel.views import staff_required

from .forms import DishForm
from .models import Dish

# Create your views here.
@method_decorator(staff_required, name="dispatch")
class DishListView(ListView):
    model = Dish
    context_object_name = "dishes"


@method_decorator(staff_required, name="dispatch")
class DishCreateView(CreateView):
    model = Dish
    form_class = DishForm
    success_url = reverse_lazy("menu:dish_list")


@method_decorator(staff_required, name="dispatch")
class DishUpdateView(UpdateView):
    model = Dish
    form_class = DishForm
    success_url = reverse_lazy("menu:dish_list")


@method_decorator(staff_required, name="dispatch")
class DishDeleteView(DeleteView):
    model = Dish
    success_url = reverse_lazy("menu:dish_list")


@staff_required
@require_POST
def toggle_dish(request, pk):
    dish = get_object_or_404(Dish, pk=pk)
    dish.is_available = not dish.is_available
    dish.save(update_fields=["is_available"])
    return redirect("menu:dish_list")