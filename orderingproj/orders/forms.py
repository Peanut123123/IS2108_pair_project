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
