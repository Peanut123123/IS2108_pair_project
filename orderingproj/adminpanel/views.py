from django.shortcuts import render
from django.contrib.auth.decorators import user_passes_test
from django.contrib.auth.views import LoginView, LogoutView
from django.urls import reverse_lazy
from .forms import StaffLoginForm

# Create your views here.
staff_required = user_passes_test(
    lambda u: u.is_staff and u.is_staff,
    login_url='adminpanel:login',
)

class StaffLoginView(LoginView):
    template_name = 'adminpanel/login.html'
    authentication_form = StaffLoginForm
    next_page = reverse_lazy('adminpanel:dashboard')

class StaffLogoutView(LogoutView):
    next_page = reverse_lazy('adminpanel:login')

@staff_required
def dashboard(request):
    return render(request, 'adminpanel/dashboard.html')