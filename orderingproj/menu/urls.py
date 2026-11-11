from django.urls import path

from . import views

app_name = "menu"

urlpatterns = [
    path("", views.DishListView.as_view(), name="dish_list"),
    path("new/", views.DishCreateView.as_view(), name="dish_create"),
    path("<int:pk>/edit/", views.DishUpdateView.as_view(), name="dish_update"),
    path("<int:pk>/delete/", views.DishDeleteView.as_view(), name="dish_delete"),
    path("<int:pk>/toggle/", views.toggle_dish, name="dish_toggle"),
]