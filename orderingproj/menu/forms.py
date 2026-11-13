from django import forms

from .models import Dish, OptionGroup, Option


class DishForm(forms.ModelForm):
    class Meta:
        model = Dish
        fields = ["name", "description", "category", "base_price", "prep_time_minutes", "is_available"]

class OptionGroupForm(forms.ModelForm):
    class Meta:
        model = OptionGroup
        fields = ["name", "min_choices", "max_choices"]

    def __init__(self, *args, dish=None, **kwargs):
        super().__init__(*args, **kwargs)
        # On create the view passes the dish; on edit it comes from the saved group.
        self.dish = dish or (self.instance.dish if self.instance.pk else None)

    def clean(self):
        cleaned = super().clean()
        low = cleaned.get("min_choices")
        high = cleaned.get("max_choices")
        if low is not None and high is not None:
            if high < 1:
                self.add_error("max_choices", "Must be at least 1.")
            elif high < low:
                self.add_error("max_choices", "Max cannot be less than min.")
        name = cleaned.get("name")
        if name and self.dish:
            clash = OptionGroup.objects.filter(dish=self.dish, name__iexact=name)
            if self.instance.pk:
                clash = clash.exclude(pk=self.instance.pk)
            if clash.exists():
                self.add_error("name", "This dish already has a group with that name.")
        return cleaned


class OptionForm(forms.ModelForm):
    class Meta:
        model = Option
        fields = ["name", "extra_price", "extra_portion_price", "is_available"]

    def __init__(self, *args, group=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.group = group or (self.instance.group if self.instance.pk else None)
        # Optional: left empty means extra portions of this option are free.
        self.fields["extra_portion_price"].required = False
        self.fields["extra_portion_price"].help_text = (
            "Charged for each portion above the group's maximum. Leave empty for free."
        )

    def clean_extra_portion_price(self):
        return self.cleaned_data.get("extra_portion_price") or 0

    def clean_name(self):
        name = self.cleaned_data["name"]
        if self.group:
            clash = Option.objects.filter(group=self.group, name__iexact=name)
            if self.instance.pk:
                clash = clash.exclude(pk=self.instance.pk)
            if clash.exists():
                raise forms.ValidationError("This group already has an option with that name.")
        return name