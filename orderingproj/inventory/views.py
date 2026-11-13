from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.utils.decorators import method_decorator
from django.views.decorators.http import require_POST
from django.views.generic import CreateView, ListView, UpdateView

from adminpanel.views import manager_required
from menu.models import Dish, Option

from .forms import DishUseForm, IngredientForm, OptionUseForm, RestockForm
from .models import DishIngredient, Ingredient, OptionIngredient
from .services import restock


@method_decorator(manager_required, name='dispatch')
class IngredientListView(ListView):
    model = Ingredient
    context_object_name = 'ingredients'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['low_count'] = sum(1 for i in context['ingredients'] if i.is_low)
        return context


@method_decorator(manager_required, name='dispatch')
class IngredientCreateView(CreateView):
    model = Ingredient
    form_class = IngredientForm
    success_url = reverse_lazy('inventory:ingredient_list')


@method_decorator(manager_required, name='dispatch')
class IngredientUpdateView(UpdateView):
    model = Ingredient
    form_class = IngredientForm
    success_url = reverse_lazy('inventory:ingredient_list')


@manager_required
def ingredient_restock(request, pk):
    ingredient = get_object_or_404(Ingredient, pk=pk)
    form = RestockForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        restock(ingredient, form.cleaned_data['quantity'])
        return redirect('inventory:ingredient_list')
    return render(request, 'inventory/ingredient_restock.html', {
        'ingredient': ingredient,
        'form': form,
        'movements': ingredient.movements.all()[:10],
    })


@manager_required
def dish_recipe(request, dish_pk):
    dish = get_object_or_404(
        Dish.objects.prefetch_related(
            'ingredient_uses__ingredient',
            'option_groups__options__ingredient_uses__ingredient',
        ),
        pk=dish_pk,
    )
    return render(request, 'inventory/dish_recipe.html', {'dish': dish})


@method_decorator(manager_required, name='dispatch')
class DishUseCreateView(CreateView):
    form_class = DishUseForm
    template_name = 'inventory/use_form.html'

    def dispatch(self, request, *args, **kwargs):
        self.dish = get_object_or_404(Dish, pk=kwargs['dish_pk'])
        return super().dispatch(request, *args, **kwargs)

    def form_valid(self, form):
        if DishIngredient.objects.filter(
            dish=self.dish, ingredient=form.cleaned_data['ingredient']
        ).exists():
            form.add_error('ingredient', 'This dish already uses that ingredient.')
            return self.form_invalid(form)
        form.instance.dish = self.dish
        return super().form_valid(form)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['title'] = f'Add ingredient to {self.dish.name}'
        context['back_url'] = self.get_success_url()
        return context

    def get_success_url(self):
        return reverse('inventory:dish_recipe', args=[self.dish.pk])


@method_decorator(manager_required, name='dispatch')
class OptionUseCreateView(CreateView):
    form_class = OptionUseForm
    template_name = 'inventory/use_form.html'

    def dispatch(self, request, *args, **kwargs):
        self.option = get_object_or_404(
            Option.objects.select_related('group__dish'), pk=kwargs['option_pk']
        )
        return super().dispatch(request, *args, **kwargs)

    def form_valid(self, form):
        if OptionIngredient.objects.filter(
            option=self.option, ingredient=form.cleaned_data['ingredient']
        ).exists():
            form.add_error('ingredient', 'This option already uses that ingredient.')
            return self.form_invalid(form)
        form.instance.option = self.option
        return super().form_valid(form)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['title'] = f'Add ingredient to {self.option.name}'
        context['back_url'] = self.get_success_url()
        return context

    def get_success_url(self):
        return reverse('inventory:dish_recipe', args=[self.option.group.dish_id])


USE_MODELS = {'dish': DishIngredient, 'option': OptionIngredient}


@manager_required
@require_POST
def remove_use(request, kind, pk):
    model = USE_MODELS.get(kind)
    if model is None:
        raise Http404
    use = get_object_or_404(model, pk=pk)
    dish_pk = use.dish_id if kind == 'dish' else use.option.group.dish_id
    use.delete()
    return redirect('inventory:dish_recipe', dish_pk=dish_pk)