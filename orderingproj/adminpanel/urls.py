from django.urls import path

from . import views
from orders.staff_views import ml_models

app_name = 'adminpanel'

urlpatterns = [
    path('login/', views.StaffLoginView.as_view(), name='login'),
    path('logout/', views.StaffLogoutView.as_view(), name='logout'),
    path('', views.dashboard, name='dashboard'),
    path('queue/', views.order_queue, name='queue'),
    path('queue/<int:pk>/advance/', views.advance_order, name='advance_order'),
    path("customers/", views.customer_list, name="customer_list"),
    path("customers/<int:pk>/", views.customer_detail, name="customer_detail"),
    path("customers/<int:pk>/toggle-active/", views.customer_toggle_active, name="customer_toggle_active"),
    path('hours/', views.opening_hours, name='opening_hours'),
    path('orders/', views.order_list, name='order_list'),
    path('sales/', views.sales_report, name='sales_report'),
    path('team/', views.staff_list, name='staff_list'),
    path('team/new/', views.staff_create, name='staff_create'),
    path('team/<int:pk>/role/', views.staff_set_role, name='staff_set_role'),
    path('team/<int:pk>/toggle-active/', views.staff_toggle_active, name='staff_toggle_active'),
    path('orders/<int:pk>/', views.order_detail, name='order_detail'),
    path('orders/<int:pk>/cancel/', views.order_cancel, name='order_cancel'),
    path('orders/<int:pk>/refund/', views.order_refund, name='order_refund'),
    path('reviews/', views.review_list, name='review_list'),
    path('reviews/<int:pk>/toggle/', views.review_toggle_visible, name='review_toggle_visible'),
    path('support/', views.support_list, name='support_list'),
    path('support/<int:pk>/', views.support_detail, name='support_detail'),
    path('accuracy/', views.prediction_accuracy, name='prediction_accuracy'),
    path('models/', ml_models, name='ml_models'),   # Bo Lin: retrain M3/M1 (orders/staff_views.py)
    path('reset/', views.reset_data, name='reset_data'),
]