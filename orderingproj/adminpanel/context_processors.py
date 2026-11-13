from . import roles


def staff_nav(request):
    """Gives the staff panel layout the user's role and the pending support count (AD-12)."""
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated or not user.is_staff:
        return {}
    is_manager = roles.is_manager(user)
    context = {"nav_is_manager": is_manager, "nav_role_label": roles.role_label(user)}
    if is_manager:
        from orders.models import SupportRequest
        context["nav_pending_support"] = SupportRequest.objects.filter(
            status=SupportRequest.PENDING).count()
    return context
