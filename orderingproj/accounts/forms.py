from django import forms
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm
from django.db import transaction

from .models import Customer


class BootstrapMixin:
    """Adds Bootstrap classes to every field so the templates stay simple."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            css = 'form-select' if isinstance(field.widget, forms.Select) else 'form-control'
            field.widget.attrs['class'] = css


class RegisterForm(BootstrapMixin, UserCreationForm):
    """Create-account form: login details plus the required customer details."""

    nickname = forms.CharField(
        max_length=30,
        help_text='What should we call you? Shown on your profile and orders.',
    )
    age = forms.IntegerField(min_value=13, max_value=100)
    employment_status = forms.ChoiceField(
        choices=[('', 'Select one')] + Customer.EMPLOYMENT_CHOICES,
    )

    class Meta(UserCreationForm.Meta):
        fields = ('username',)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # The 150-character limit still applies; it just isn't shown.
        self.fields['username'].help_text = 'Letters, digits and special characters only.'

    def save(self, commit=True):
        # Save the User and the Customer together, so we never end up with
        # a login that has no customer profile.
        with transaction.atomic():
            user = super().save(commit=True)
            Customer.objects.create(
                user=user,
                nickname=self.cleaned_data['nickname'],
                age=self.cleaned_data['age'],
                employment_status=self.cleaned_data['employment_status'],
            )
        return user


class LoginForm(BootstrapMixin, AuthenticationForm):
    pass
