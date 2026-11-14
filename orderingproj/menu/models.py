from django.db import models
from django.core.validators import MinValueValidator

# Create your models here.
class Dish(models.Model):
    MAIN = 'main'
    SIDE = 'side'
    DRINK = 'drink'
    CATEGORY_CHOICES = [(MAIN, 'Main'), (SIDE, 'Side'), (DRINK, 'Drink')]

    name = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True)
    category = models.CharField(max_length=10, choices=CATEGORY_CHOICES, default=MAIN)
    base_price = models.DecimalField(max_digits=6, decimal_places=2, validators=[MinValueValidator(0)])
    prep_time_minutes = models.PositiveSmallIntegerField(default=10, validators=[MinValueValidator(1)])
    is_available = models.BooleanField(default=True)

    class Meta:
        ordering = ['category', 'name']

    def __str__(self):
        return self.name

    @property
    def sold_out(self):
        """True when staff marked the dish unavailable, or when a group the
        customer must choose from (min_choices of 1 or more) has no available
        option left (e.g. both wraps are out), so it cannot be ordered."""
        if not self.is_available:
            return True
        return any(
            group.min_choices >= 1 and not any(o.is_available for o in group.options.all())
            for group in self.option_groups.all()
        )

class OptionGroup(models.Model):
    dish = models.ForeignKey(Dish, related_name="option_groups", on_delete=models.CASCADE)
    name = models.CharField(max_length=50)  # e.g. "Protein"
    min_choices = models.PositiveSmallIntegerField(default=0)
    max_choices = models.PositiveSmallIntegerField(default=1)
    # Hard cap on portions in this group (included + extra). Empty means no group cap.
    max_portions = models.PositiveSmallIntegerField(null=True, blank=True)

    class Meta:
        unique_together = ("dish", "name")

    def __str__(self):
        return f"{self.dish.name} - {self.name}"


class Option(models.Model):
    group = models.ForeignKey(OptionGroup, related_name="options", on_delete=models.CASCADE)
    name = models.CharField(max_length=50)  # e.g. "Chicken"
    extra_price = models.DecimalField(
        max_digits=6, decimal_places=2, default=0, validators=[MinValueValidator(0)]
    )
    # Charged for each portion of this option beyond the group's max_choices
    # (e.g. a 4th filling when the group allows 3).
    extra_portion_price = models.DecimalField(
        max_digits=6, decimal_places=2, default=0, validators=[MinValueValidator(0)]
    )
    # Staff decide per option whether a customer can order more than one portion.
    allow_extra_portions = models.BooleanField(default=False)
    # When chosen, no other option in the group can be chosen with it (e.g. an "Ultimate" combo).
    exclusive = models.BooleanField(default=False)
    is_available = models.BooleanField(default=True)

    class Meta:
        unique_together = ("group", "name")

    def __str__(self):
        return self.name
