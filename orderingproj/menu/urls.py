from django.urls import path

from . import views

app_name = "menu"

urlpatterns = [
    path("", views.DishListView.as_view(), name="dish_list"),
    path("new/", views.DishCreateView.as_view(), name="dish_create"),
    path("<int:pk>/edit/", views.DishUpdateView.as_view(), name="dish_update"),
    path("<int:pk>/delete/", views.DishDeleteView.as_view(), name="dish_delete"),
    path("<int:pk>/toggle/", views.toggle_dish, name="dish_toggle"),
    path("<int:dish_pk>/options/", views.DishOptionsView.as_view(), name="dish_options"),
    path("<int:dish_pk>/groups/new/", views.GroupCreateView.as_view(), name="group_create"),
    path("groups/<int:pk>/edit/", views.GroupUpdateView.as_view(), name="group_update"),
    path("groups/<int:pk>/delete/", views.GroupDeleteView.as_view(), name="group_delete"),
    path("groups/<int:group_pk>/options/new/", views.OptionCreateView.as_view(), name="option_create"),
    path("options/<int:pk>/edit/", views.OptionUpdateView.as_view(), name="option_update"),
    path("options/<int:pk>/delete/", views.OptionDeleteView.as_view(), name="option_delete"),
    path("options/<int:pk>/toggle/", views.toggle_option, name="option_toggle"),
]