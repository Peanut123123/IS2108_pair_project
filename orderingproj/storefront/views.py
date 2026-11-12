from django.shortcuts import render

from orders.views import current_wait_minutes

# Create your views here.
def home(request):
    return render(request, 'storefront/home.html', {'wait': current_wait_minutes()})