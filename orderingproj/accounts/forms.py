from django import forms
from django.contrib.auth.forms import AuthenticationForm, PasswordChangeForm, UserCreationForm
from django.contrib.auth.models import User
from django.contrib.auth.validators import UnicodeUsernameValidator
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


class DeactivatedMessageMixin:
    """Tell a deactivated user so, instead of the generic "wrong username or
    password" error. Only shown when the password is right, so the message
    never reveals whether an account exists."""

    def get_invalid_login_error(self):
        username = self.cleaned_data.get('username')
        password = self.cleaned_data.get('password')
        user = User.objects.filter(username=username).first() if username else None
        if user is not None and not user.is_active and password and user.check_password(password):
            return forms.ValidationError(
                'This account has been deactivated. Please contact the outlet.',
                code='deactivated',
            )
        return super().get_invalid_login_error()


class LoginForm(DeactivatedMessageMixin, BootstrapMixin, AuthenticationForm):
    pass


class EditProfileForm(BootstrapMixin, forms.ModelForm):
    """Edit profile (SF-16): every customer detail plus the username.

    Age and employment status feed the M1 recommendation, so changing them
    changes the recommended dish for customers with fewer than 3 orders.
    """

    username = forms.CharField(
        max_length=150,
        # Same rule as registration (Django's built-in username check).
        validators=[UnicodeUsernameValidator()],
        help_text='Letters, digits and special characters only.',
    )

    class Meta:
        model = Customer
        fields = ('nickname', 'age', 'employment_status')

    def __init__(self, *args, user, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)
        self.fields['username'].initial = user.username
        self.fields['age'].widget.attrs.update({'min': 13, 'max': 100})

    def clean_username(self):
        username = self.cleaned_data['username'].strip()
        taken = User.objects.filter(username__iexact=username).exclude(pk=self.user.pk)
        if taken.exists():
            raise forms.ValidationError('That username is already taken.')
        return username

    def save(self, commit=True):
        with transaction.atomic():
            self.user.username = self.cleaned_data['username']
            self.user.save(update_fields=['username'])
            return super().save(commit=commit)


class ChangePasswordForm(BootstrapMixin, PasswordChangeForm):
    """Django's built-in change-password form, styled like our other forms."""
