"""One-off: create the missing ingredients and attach recipes to every option.

Run from the orderingproj folder:   python manage.py shell < ../seed_recipes.py
Safe to run twice (it updates quantities instead of duplicating). It never changes stock levels.
"""
from decimal import Decimal

from inventory.models import DishIngredient, Ingredient, OptionIngredient
from menu.models import Dish, Option

# Ingredients created only if missing: (unit, low-stock threshold). Stock starts at 0.
NEW_INGREDIENTS = {
    "Beetroot": ("g", 200), "Broccoli": ("g", 200), "Edamame": ("g", 200),
    "Seaweed salad": ("g", 200), "Smoky egg mayo": ("g", 200), "Soba": ("g", 200),
    "Sautéed Brussels sprouts": ("g", 200),
}
for name, (unit, low) in NEW_INGREDIENTS.items():
    Ingredient.objects.get_or_create(name=name, defaults={"unit": unit, "stock_quantity": 0, "low_stock_threshold": low})

# Used by every unit of the dish.
DISH_RECIPES = {
    "Burrito": {"Foil wrap": 1},
    "Kebab": {"Foil wrap": 1},
    "Quesadilla": {"Takeaway box": 1},
    "Daily Bowl": {"Takeaway box": 1},
}

# Used by one portion of an option (the same option name means the same recipe in every dish).
# "No Base" and "No Sauce" use nothing.
OPTION_RECIPES = {
    "Regular": {"Flour tortilla": 1},
    "Wholemeal": {"Wholemeal tortilla": 1},
    "Chicken": {"Chicken (cooked)": 100},
    "Beef": {"Beef (cooked)": 100},
    "Ultimate (Beef & Chicken)": {"Beef (cooked)": 60, "Chicken (cooked)": 60},
    "Lettuce": {"Lettuce": 20}, "Cabbage": {"Cabbage": 20}, "Onions": {"Onions": 15},
    "Tomatoes": {"Tomatoes": 25}, "Cucumbers": {"Cucumbers": 20},
    "Tomato Salsa": {"Tomato salsa": 30}, "Sour Cream": {"Sour cream": 20},
    "Roasted Sesame": {"Roasted Sesame sauce": 15}, "Honey Mustard": {"Honey Mustard sauce": 15},
    "Smoky BBQ": {"Smoky BBQ sauce": 15}, "Sweet Thai": {"Sweet Thai sauce": 15},
    "Habanero": {"Habanero sauce": 15}, "Habenero": {"Habanero sauce": 15},
    "Mayo Cucumber": {"Mayo Cucumber sauce": 15}, "Wasabi Mayo": {"Wasabi Mayo sauce": 15},
    "Mayonnaise": {"Mayonnaise sauce": 15}, "Yuzu Sesame": {"Yuzu Sesame sauce": 15},
    "Butter Corn": {"Butter corn": 30}, "Adobo Black Beans": {"Adobo black beans": 40},
    "Cilantro Rice": {"Cilantro rice": 50}, "Couscous": {"Couscous": 40},
    "Mashed Potatoes": {"Mashed potatoes": 50}, "Cranberry Macaroni": {"Cranberry macaroni": 50},
    "Black Pepper Quinoa": {"Black pepper quinoa": 50}, "Sautéed Brussels Sprouts": {"Sautéed Brussels sprouts": 40},
    "Smoky Egg Mayo": {"Smoky egg mayo": 40}, "Beetroot": {"Beetroot": 30}, "Seaweed Salad": {"Seaweed salad": 30},
    "Broccoli": {"Broccoli": 40}, "Soba": {"Soba": 50}, "Edamame": {"Edamame": 30},
}

problems, made = [], 0
for dish_name, uses in DISH_RECIPES.items():
    dish = Dish.objects.filter(name=dish_name).first()
    if dish is None:
        problems.append(f"dish not found: {dish_name}")
        continue
    for ing_name, qty in uses.items():
        ing = Ingredient.objects.filter(name=ing_name).first()
        if ing is None:
            problems.append(f"ingredient not found: {ing_name} (for {dish_name})")
            continue
        DishIngredient.objects.update_or_create(dish=dish, ingredient=ing, defaults={"quantity": Decimal(qty)})
        made += 1

skipped = []
for option in Option.objects.select_related("group__dish"):
    uses = OPTION_RECIPES.get(option.name)
    if uses is None:
        skipped.append(f"{option.group.dish.name} / {option.group.name} / {option.name}")
        continue
    for ing_name, qty in uses.items():
        ing = Ingredient.objects.filter(name=ing_name).first()
        if ing is None:
            problems.append(f"ingredient not found: {ing_name} (for {option.name})")
            continue
        OptionIngredient.objects.update_or_create(option=option, ingredient=ing, defaults={"quantity": Decimal(qty)})
        made += 1

print(f"Recipe lines saved: {made}")
print("Options left without a recipe (expected: No Base / No Sauce):", skipped or "none")
print("Problems:", problems or "none")
