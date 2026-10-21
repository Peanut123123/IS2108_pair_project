from django.urls import path
from . import views

urlpatterns = [
    path('', views.menu, name='menu'),
    path('dish/<int:dish_id>/', views.customise, name='customise'),
    path('cart/', views.cart, name='cart'),
    path('checkout/', views.checkout, name='checkout'),
]