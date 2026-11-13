from django.contrib import messages
from django.contrib.auth import login, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView
from django.shortcuts import redirect, render

from .forms import ChangePasswordForm, EditProfileForm, LoginForm, RegisterForm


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


@login_required
def edit_profile(request):
    customer = getattr(request.user, 'customer', None)
    if customer is None:
        # Staff accounts have no customer profile to edit.
        messages.info(request, 'This account has no customer profile to edit.')
        return redirect('accounts:profile')

    if request.method == 'POST':
        form = EditProfileForm(request.POST, instance=customer, user=request.user)
        if form.is_valid():
            form.save()
            messages.success(request, 'Your profile has been updated.')
            return redirect('accounts:profile')
    else:
        form = EditProfileForm(instance=customer, user=request.user)

    return render(request, 'accounts/edit_profile.html', {'form': form})


@login_required
def change_password(request):
    if request.method == 'POST':
        form = ChangePasswordForm(request.user, request.POST)
        if form.is_valid():
            user = form.save()
            # Keep the customer logged in after the password changes.
            update_session_auth_hash(request, user)
            messages.success(request, 'Your password has been changed.')
            return redirect('accounts:profile')
    else:
        form = ChangePasswordForm(request.user)

    return render(request, 'accounts/change_password.html', {'form': form})
