import re

from django import forms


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
