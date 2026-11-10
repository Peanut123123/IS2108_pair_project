from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models


class Customer(models.Model):
    """Profile for a storefront customer (SF-05).

    Login details (username, password) live in Django's built-in User model.
    This model adds the customer details collected at registration. Age and
    employment status are also inputs to the preferred-dish model (M1).
    """

    EMPLOYMENT_CHOICES = [
        ('student', 'Student'),
        ('full_time', 'Employed full-time'),
        ('part_time', 'Employed part-time'),
        ('self_employed', 'Self-employed'),
        ('not_working', 'Not working'),
        ('retired', 'Retired'),
    ]

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='customer',
    )
    nickname = models.CharField(max_length=30)
    age = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(13), MaxValueValidator(100)],
    )
    employment_status = models.CharField(max_length=20, choices=EMPLOYMENT_CHOICES)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f'{self.nickname} ({self.user.username})'
