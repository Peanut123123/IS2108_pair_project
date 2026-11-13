import re

from django import forms

from .models import SupportRequest


class GuestPhoneForm(forms.Form):
    """Phone number a guest gives before ordering, so staff can identify
    who placed the order (SF-06)."""

    phone = forms.CharField(
        label='Mobile number',
        max_length=20,
        widget=forms.TextInput(attrs={
            'class': 'form-control form-control-lg',
            'inputmode': 'tel',
            'autocomplete': 'tel',
            'placeholder': 'e.g. 9123 4567',
        }),
    )

    def clean_phone(self):
        """Accept '91234567', '9123 4567' or '+65 9123 4567' and store
        the 8 digits only. Singapore mobile numbers start with 8 or 9."""
        digits = re.sub(r'[\s-]', '', self.cleaned_data['phone'])
        if digits.startswith('+65'):
            digits = digits[3:]
        if not re.fullmatch(r'[89]\d{7}', digits):
            raise forms.ValidationError('Enter a Singapore mobile number with 8 digits, starting with 8 or 9.')
        return digits


class ReviewForm(forms.Form):
    """Rate a collected order from 1 to 5 stars, with an optional comment (SF-14)."""

    rating = forms.TypedChoiceField(
        choices=[(n, f'{n} star{"s" if n > 1 else ""}') for n in range(5, 0, -1)],
        coerce=int,
        widget=forms.RadioSelect,
        error_messages={'required': 'Please choose a rating from 1 to 5 stars.'},
    )
    comment = forms.CharField(
        required=False,
        max_length=1000,
        widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 4,
                                     'placeholder': 'Tell us what you liked or what we could do better (optional)'}),
    )


class SupportRequestForm(forms.Form):
    """Report a problem with a collected order (SF-15)."""

    WHOLE_ORDER = 'whole'

    category = forms.ChoiceField(
        choices=SupportRequest.CATEGORY_CHOICES,
        widget=forms.RadioSelect,
        error_messages={'required': 'Please choose what kind of problem it is.'},
    )
    other_detail = forms.CharField(
        required=False,
        max_length=100,
        label='Short description of the problem',
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. Order was cold'}),
    )
    item = forms.ChoiceField(
        label='Which item is it about?',
        widget=forms.Select(attrs={'class': 'form-select'}),
        error_messages={'required': 'Please choose an item, or "The whole order".'},
    )
    description = forms.CharField(
        label='What went wrong?',
        max_length=1000,
        widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 5,
                                     'placeholder': 'Tell us what happened so we can put it right.'}),
        error_messages={'required': 'Please describe what went wrong.'},
    )

    def __init__(self, *args, order, **kwargs):
        super().__init__(*args, **kwargs)
        self.order = order
        choices = [('', 'Choose an item'), (self.WHOLE_ORDER, 'The whole order')]
        choices += [(str(item.pk), f'{item.quantity} \u00d7 {item.dish_name}') for item in order.items.all()]
        self.fields['item'].choices = choices

    def clean(self):
        cleaned = super().clean()
        if cleaned.get('category') == SupportRequest.OTHER and not cleaned.get('other_detail', '').strip():
            self.add_error('other_detail', 'Please give a short description of the problem.')
        return cleaned

    def selected_item(self):
        """The chosen OrderItem, or None for the whole order."""
        value = self.cleaned_data['item']
        if value == self.WHOLE_ORDER:
            return None
        return self.order.items.get(pk=int(value))
