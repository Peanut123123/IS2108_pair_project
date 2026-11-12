from django.urls import path

from . import views

app_name = 'inventory'

urlpatterns = [
    path('', views.IngredientListView.as_view(), name='ingredient_list'),
    path('new/', views.IngredientCreateView.as_view(), name='ingredient_create'),
    path('<int:pk>/edit/', views.IngredientUpdateView.as_view(), name='ingredient_update'),
    path('<int:pk>/restock/', views.ingredient_restock, name='ingredient_restock'),
    path('recipes/<int:dish_pk>/', views.dish_recipe, name='dish_recipe'),
    path('recipes/<int:dish_pk>/add/', views.DishUseCreateView.as_view(), name='dish_use_add'),
    path('recipes/options/<int:option_pk>/add/', views.OptionUseCreateView.as_view(), name='option_use_add'),
    path('recipes/<str:kind>/<int:pk>/remove/', views.remove_use, name='remove_use'),
]