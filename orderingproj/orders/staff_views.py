"""Manager-only "Models" page in the staff panel: see which version of M3 and
M1 the app is using, retrain them from real orders, or go back to the
original notebook models. The training code is in orders/retrain.py."""
from django.contrib import messages
from django.shortcuts import redirect, render

from adminpanel.views import manager_required

from . import ml, recommendations, retrain

MODELS = {
    'm3': ('Ready-time estimate (M3)', ml, retrain.retrain_m3),
    'm1': ('Dish recommendation (M1)', recommendations, retrain.retrain_m1),
}


@manager_required
def ml_models(request):
    if request.method == 'POST':
        key, action = request.POST.get('model'), request.POST.get('action')
        if key in MODELS:
            title, module, retrain_fn = MODELS[key]
            if action == 'retrain':
                ok, message = retrain_fn()
                (messages.success if ok else messages.error)(request, message)
            elif action == 'reset':
                retrain.reset_to_original(module)
                messages.success(request, f'{title} is back to the original model from the notebook.')
        return redirect('adminpanel:ml_models')

    usable = retrain.usable_rows()
    cards = []
    for key, (title, module, _) in MODELS.items():
        status = retrain.model_status(module)
        cards.append({
            'key': key,
            'title': title,
            'retrained': status['retrained'],
            'bundle': status['bundle'],
            'usable': usable[key],
            'enough': usable[key] >= retrain.MIN_ROWS,
        })
    return render(request, 'orders/staff_models.html', {'cards': cards, 'min_rows': retrain.MIN_ROWS})
