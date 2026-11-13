"""AD-12: staff roles.

Two roles, kept as a Django Group so no new model is needed:
  * Kitchen staff: members of the "Kitchen" group. They can only use the order queue.
  * Manager: every other staff user (and every superuser). They can use the whole panel.
"""
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.db.models import Q

KITCHEN_GROUP = "Kitchen"
MANAGER = "manager"
KITCHEN = "kitchen"
ROLE_CHOICES = [(MANAGER, "Manager"), (KITCHEN, "Kitchen staff")]


def is_kitchen(user):
    return not user.is_superuser and user.groups.filter(name=KITCHEN_GROUP).exists()


def is_manager(user):
    return user.is_authenticated and user.is_active and user.is_staff and not is_kitchen(user)


def role_of(user):
    return KITCHEN if is_kitchen(user) else MANAGER


def role_label(user):
    return dict(ROLE_CHOICES)[role_of(user)]


def set_role(user, role):
    group, _ = Group.objects.get_or_create(name=KITCHEN_GROUP)
    if role == KITCHEN:
        user.groups.add(group)
    else:
        user.groups.remove(group)


def active_managers():
    """Active staff accounts that can use the whole panel."""
    User = get_user_model()
    return User.objects.filter(is_staff=True, is_active=True).filter(
        Q(is_superuser=True) | ~Q(groups__name=KITCHEN_GROUP)
    )
