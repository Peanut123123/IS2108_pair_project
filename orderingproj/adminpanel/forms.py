from django import forms
from django.core.exceptions import ValidationError
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.forms import modelformset_factory

from accounts.forms import DeactivatedMessageMixin
from orders.models import SupportRequest

from .models import OpeningHours
from .roles import ROLE_CHOICES


class StaffLoginForm(DeactivatedMessageMixin, AuthenticationForm):
    def confirm_login_allowed(self, user):
        super().confirm_login_allowed(user)
        if not user.is_staff:
            raise forms.ValidationError(
                "This account does not have staff access.", code="not_staff"
            )

class OpeningHoursForm(forms.ModelForm):
    class Meta:
        model = OpeningHours
        fields = ['open_time', 'close_time', 'is_closed']
        widgets = {
            'open_time': forms.TimeInput(format='%H:%M', attrs={'type': 'time'}),
            'close_time': forms.TimeInput(format='%H:%M', attrs={'type': 'time'}),
        }


OpeningHoursFormSet = modelformset_factory(OpeningHours, form=OpeningHoursForm, extra=0)

class SupportReplyForm(forms.ModelForm):
    class Meta:
        model = SupportRequest
        fields = ['staff_reply', 'resolution']
        widgets = {'staff_reply': forms.Textarea(attrs={'rows': 4, 'cols': 50})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['staff_reply'].required = True
        self.fields['resolution'].required = True


MAX_REPORT_DAYS = 366


class DateRangeForm(forms.Form):
    start = forms.DateField(widget=forms.DateInput(attrs={'type': 'date'}))
    end = forms.DateField(widget=forms.DateInput(attrs={'type': 'date'}))

    def clean(self):
        cleaned = super().clean()
        start, end = cleaned.get('start'), cleaned.get('end')
        if start and end:
            if start > end:
                raise ValidationError('The start date must be on or before the end date.')
            if (end - start).days >= MAX_REPORT_DAYS:
                raise ValidationError(f'Please choose a range of at most {MAX_REPORT_DAYS} days.')
        return cleaned


class StaffCreateForm(forms.Form):
    username = forms.CharField(max_length=150)
    password = forms.CharField(widget=forms.PasswordInput)
    role = forms.ChoiceField(choices=ROLE_CHOICES)

    def clean_username(self):
        username = self.cleaned_data['username'].strip()
        if get_user_model().objects.filter(username__iexact=username).exists():
            raise ValidationError('That username is already taken.')
        return username

    def clean_password(self):
        password = self.cleaned_data['password']
        validate_password(password)
        return password
