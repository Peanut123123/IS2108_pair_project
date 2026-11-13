from django.urls import path

from . import views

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
]