from datetime import datetime, timedelta

from django.utils import timezone

from .models import DEFAULT_CLOSE, DEFAULT_OPEN, OpeningHours


def is_pickup_slot_available(slot_datetime):
    """True if the shop is open at this pickup time (AD-13).

    The closing time itself is allowed: with hours of 11:00-21:00, a 21:00 pickup is fine.
    A weekday with no saved hours uses the defaults (11:00-21:00).
    """
    if timezone.is_naive(slot_datetime):
        slot_datetime = timezone.make_aware(slot_datetime)
    local = timezone.localtime(slot_datetime)
    hours = OpeningHours.objects.filter(weekday=local.weekday()).first()
    if hours is None:
        return DEFAULT_OPEN <= local.time() <= DEFAULT_CLOSE
    if hours.is_closed:
        return False
    return hours.open_time <= local.time() <= hours.close_time


def next_opening(moment):
    """The next time the shop opens after this moment (an aware datetime), or None if
    it never opens in the coming week. A weekday with no saved hours uses the defaults."""
    local = timezone.localtime(moment)
    for offset in range(8):
        day = local.date() + timedelta(days=offset)
        hours = OpeningHours.objects.filter(weekday=day.weekday()).first()
        if hours is None:
            opens, closed = DEFAULT_OPEN, False
        else:
            opens, closed = hours.open_time, hours.is_closed
        if closed:
            continue
        start = timezone.make_aware(datetime.combine(day, opens))
        if start > local:
            return start
    return None
