from django.shortcuts import render, get_object_or_404, redirect
from django.urls import reverse, reverse_lazy
from django.utils.decorators import method_decorator
from django.views.decorators.http import require_POST
from django.views.generic import CreateView, DeleteView, ListView, UpdateView, DetailView

from adminpanel.views import manager_required

from .forms import DishForm, OptionGroupForm, OptionForm
from .models import Dish, OptionGroup, Option

# Create your views here.
@method_decorator(manager_required, name="dispatch")
class DishListView(ListView):
    model = Dish
    context_object_name = "dishes"


@method_decorator(manager_required, name="dispatch")
class DishCreateView(CreateView):
    model = Dish
    form_class = DishForm
    success_url = reverse_lazy("menu:dish_list")


@method_decorator(manager_required, name="dispatch")
class DishUpdateView(UpdateView):
    model = Dish
    form_class = DishForm
    success_url = reverse_lazy("menu:dish_list")


@method_decorator(manager_required, name="dispatch")
class DishDeleteView(DeleteView):
    model = Dish
    success_url = reverse_lazy("menu:dish_list")


@manager_required
@require_POST
def toggle_dish(request, pk):
    dish = get_object_or_404(Dish, pk=pk)
    dish.is_available = not dish.is_available
    dish.save(update_fields=["is_available"])
    return redirect("menu:dish_list")

@method_decorator(manager_required, name="dispatch")
class DishOptionsView(DetailView):
    model = Dish
    template_name = "menu/dish_options.html"
    context_object_name = "dish"
    pk_url_kwarg = "dish_pk"

    def get_queryset(self):
        return Dish.objects.prefetch_related("option_groups__options")


@method_decorator(manager_required, name="dispatch")
class GroupCreateView(CreateView):
    model = OptionGroup
    form_class = OptionGroupForm
    template_name = "menu/group_form.html"

    def dispatch(self, request, *args, **kwargs):
        self.dish = get_object_or_404(Dish, pk=kwargs["dish_pk"])
        return super().dispatch(request, *args, **kwargs)

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["dish"] = self.dish
        return kwargs

    def form_valid(self, form):
        form.instance.dish = self.dish
        return super().form_valid(form)

    def get_success_url(self):
        return reverse("menu:dish_options", args=[self.dish.pk])

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["dish"] = self.dish
        return ctx


@method_decorator(manager_required, name="dispatch")
class GroupUpdateView(UpdateView):
    model = OptionGroup
    form_class = OptionGroupForm
    template_name = "menu/group_form.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["dish"] = self.object.dish
        return ctx

    def get_success_url(self):
        return reverse("menu:dish_options", args=[self.object.dish_id])


@method_decorator(manager_required, name="dispatch")
class GroupDeleteView(DeleteView):
    model = OptionGroup
    template_name = "menu/group_confirm_delete.html"

    def get_success_url(self):
        return reverse("menu:dish_options", args=[self.object.dish_id])


@method_decorator(manager_required, name="dispatch")
class OptionCreateView(CreateView):
    model = Option
    form_class = OptionForm
    template_name = "menu/option_form.html"

    def dispatch(self, request, *args, **kwargs):
        self.group = get_object_or_404(OptionGroup, pk=kwargs["group_pk"])
        return super().dispatch(request, *args, **kwargs)

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["group"] = self.group
        return kwargs

    def form_valid(self, form):
        form.instance.group = self.group
        return super().form_valid(form)

    def get_success_url(self):
        return reverse("menu:dish_options", args=[self.group.dish_id])

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["group"] = self.group
        ctx["dish"] = self.group.dish
        return ctx


@method_decorator(manager_required, name="dispatch")
class OptionUpdateView(UpdateView):
    model = Option
    form_class = OptionForm
    template_name = "menu/option_form.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["group"] = self.object.group
        ctx["dish"] = self.object.group.dish
        return ctx

    def get_success_url(self):
        return reverse("menu:dish_options", args=[self.object.group.dish_id])


@method_decorator(manager_required, name="dispatch")
class OptionDeleteView(DeleteView):
    model = Option
    template_name = "menu/option_confirm_delete.html"

    def get_success_url(self):
        return reverse("menu:dish_options", args=[self.object.group.dish_id])


@manager_required
@require_POST
def toggle_option(request, pk):
    option = get_object_or_404(Option, pk=pk)
    option.is_available = not option.is_available
    option.save(update_fields=["is_available"])
    return redirect("menu:dish_options", dish_pk=option.group.dish_id)