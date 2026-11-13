from datetime import time

from django.core.exceptions import ValidationError
from django.db import models

WEEKDAYS = [
    (0, 'Monday'), (1, 'Tuesday'), (2, 'Wednesday'), (3, 'Thursday'),
    (4, 'Friday'), (5, 'Saturday'), (6, 'Sunday'),
]

# Used when a weekday has no saved row yet (AD-13).
DEFAULT_OPEN = time(11, 0)
DEFAULT_CLOSE = time(21, 0)


class OpeningHours(models.Model):
    """One row per weekday. Customers can only pick pickup times inside these hours (AD-13)."""

    weekday = models.PositiveSmallIntegerField(choices=WEEKDAYS, unique=True)
    open_time = models.TimeField(default=DEFAULT_OPEN)
    close_time = models.TimeField(default=DEFAULT_CLOSE)
    is_closed = models.BooleanField(default=False, help_text='Tick if the shop is closed all day.')

    class Meta:
        ordering = ['weekday']
        verbose_name_plural = 'opening hours'

    def clean(self):
        if not self.is_closed and self.open_time and self.close_time \
                and self.close_time <= self.open_time:
            raise ValidationError('Closing time must be after opening time.')

    def __str__(self):
        if self.is_closed:
            return f'{self.get_weekday_display()}: closed'
        return f'{self.get_weekday_display()}: {self.open_time:%H:%M}-{self.close_time:%H:%M}'
