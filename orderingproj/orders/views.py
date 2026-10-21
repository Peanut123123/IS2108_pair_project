from django.shortcuts import render, redirect

DISHES = [
    {
        'id': 1, 'name': 'Burrito', 'price': '8.50', 'prep_time': 12,
        'groups': [
            {'name': 'Wrap', 'max': 1, 'options': ['Flour', 'Wholewheat']},
            {'name': 'Protein', 'max': 1, 'options': ['Chicken', 'Beef', 'Lamb']},
            {'name': 'Fillings', 'max': 3, 'options': ['Beans', 'Cheese', 'Salsa', 'Guacamole']},
            {'name': 'Sauce', 'max': 2, 'options': ['Garlic', 'Chilli', 'Tahini']}
        ],
    },
    {
        'id': 2, 'name': 'Kebab', 'price': '6.50', 'prep_time': 5,
        'groups': [
            {'name': 'Bread', 'max': 1, 'options': ['Pita', 'Wrap']},
            {'name': 'Meat', 'max': 1, 'options': ['Chicken', 'Lamb']},
            {'name': 'Fillings', 'max': 2, 'options': ['Beans', 'Cheese', 'Salsa', 'Guacamole']},
            {'name': 'Sauce', 'max': 2, 'options': ['Garlic', 'Chilli', 'Tahini']},
        ],
    },
    {
        'id': 3, 'name': 'Rice Bowl', 'price': '8.00', 'prep_time': 8,
        'groups': [
            {'name': 'Base', 'max': 1, 'options': ['White Rice', 'Brown Rice']},
            {'name': 'Protein', 'max': 2, 'options': ['Chicken', 'Beef', 'Lamb']},
            {'name': 'Sides', 'max': 2, 'options': ['Egg', 'Corn', 'potato', 'Salad', 'Edamame']},
            {'name': 'Sauce', 'max': 2, 'options': ['Garlic', 'Chilli', 'Tahini']},
        ],
    },
]


def menu(request):
    return render(request, 'orders/orders.html', {'dishes': DISHES})

def customise(request, dish_id):
    dish = None
    for d in DISHES:
        if d['id'] == dish_id:
            dish = d

    error = None

    if request.method == 'POST' and dish:
        choices = []
        for group in dish['groups']:
            picked = request.POST.getlist(group['name'])
            if len(picked) > group['max']:
                error = f"You can only pick up to {group['max']} for {group['name']}."
            if picked:
                choices.append({'group': group['name'], 'picked': picked})

        if error is None:
            items = request.session.get('cart', [])
            items.append({
                'dish_id': dish['id'],
                'name': dish['name'],
                'price': dish['price'],
                'choices': choices,
            })
            request.session['cart'] = items
            return redirect('cart')

    return render(request, 'orders/customise.html', {'dish': dish, 'error': error})


def cart(request):
    items = request.session.get('cart', [])
    total = 0
    for item in items:
        total = total + float(item['price'])
    return render(request, 'orders/cart.html', {'items': items, 'total': f"{total:.2f}"})

def checkout(request):
    items = request.session.get('cart', [])
    total = 0
    for item in items:
        total = total + float(item['price'])

    if request.method == 'POST' and items:
        request.session['cart'] = []
        return render(request, 'orders/confirmation.html', {'items': items, 'total': f"{total:.2f}"})

    return render(request, 'orders/checkout.html', {'items': items, 'total': f"{total:.2f}"})