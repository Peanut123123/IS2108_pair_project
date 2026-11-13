from django.urls import path
from . import views

urlpatterns = [
    path('', views.menu, name='menu'),
    path('guest/', views.guest_start, name='guest_start'),
    path('dish/<int:dish_id>/', views.customise, name='customise'),
    path('cart/', views.cart, name='cart'),
    path('cart/add-on/<int:dish_id>/', views.add_addon, name='add_addon'),
    path('cart/<int:index>/edit/', views.edit_cart_item, name='edit_cart_item'),
    path('cart/<int:index>/quantity/', views.update_quantity, name='update_quantity'),
    path('cart/<int:index>/remove/', views.remove_cart_item, name='remove_cart_item'),
    path('checkout/', views.checkout, name='checkout'),
    path('payment/', views.payment, name='payment'),
    path('order/<int:order_id>/', views.order_confirmation, name='order_confirmation'),
    path('order/<int:order_id>/track/', views.order_tracking, name='order_tracking'),
    path('order/<int:order_id>/cancel/', views.cancel_order, name='cancel_order'),
    path('order/<int:order_id>/review/', views.review_order, name='review_order'),
    path('order/<int:order_id>/report-problem/', views.report_problem, name='report_problem'),
    path('order/<int:order_id>/support/', views.support_requests, name='support_requests'),
    path('history/', views.order_history, name='order_history'),
    path('order/<int:order_id>/reorder/', views.reorder, name='reorder'),
]