from decimal import Decimal

from django import forms

from .models import DishIngredient, Ingredient, OptionIngredient


class IngredientForm(forms.ModelForm):
    class Meta:
        model = Ingredient
        fields = ['name', 'unit', 'low_stock_threshold']


class RestockForm(forms.Form):
    quantity = forms.DecimalField(min_value=Decimal('0.01'), max_digits=10, decimal_places=2)


class DishUseForm(forms.ModelForm):
    class Meta:
        model = DishIngredient
        fields = ['ingredient', 'quantity']


class OptionUseForm(forms.ModelForm):
    class Meta:
        model = OptionIngredient
        fields = ['ingredient', 'quantity']