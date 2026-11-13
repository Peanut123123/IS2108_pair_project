from django import forms
from django.contrib.auth.forms import AuthenticationForm
from django.forms import modelformset_factory

from orders.models import SupportRequest

from .models import OpeningHours


class StaffLoginForm(AuthenticationForm):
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
