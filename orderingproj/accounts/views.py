from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView
from django.shortcuts import redirect, render

from .forms import LoginForm, RegisterForm


def register(request):
    if request.user.is_authenticated:
        return redirect('menu')

    if request.method == 'POST':
        form = RegisterForm(request.POST)
        if form.is_valid():
            user = form.save()
            login(request, user)
            messages.success(request, f'Welcome, {user.customer.nickname}! Your account has been created.')
            return redirect('menu')
    else:
        form = RegisterForm()

    return render(request, 'accounts/register.html', {'form': form})


class CustomerLoginView(LoginView):
    template_name = 'accounts/login.html'
    authentication_form = LoginForm
    redirect_authenticated_user = True


@login_required
def profile(request):
    customer = getattr(request.user, 'customer', None)
    return render(request, 'accounts/profile.html', {'customer': customer})
