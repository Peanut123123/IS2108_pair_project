from django.db import models


class Order(models.Model):
    """A paid order placed through the storefront (SF-08).

    Each item stores a snapshot of the dish name and price at the time of
    ordering, so old orders stay correct even if the menu changes later.
    """

    STATUS_CHOICES = [
        ('received', 'Received'),
        ('preparing', 'Being prepared'),
        ('ready', 'Ready for pickup'),
        ('collected', 'Collected'),
        ('cancelled', 'Cancelled'),
    ]
    # Orders the kitchen still has to deal with.
    CURRENT_STATUSES = ['received', 'preparing', 'ready']

    PAYMENT_CHOICES = [
        ('paid', 'Paid'),
        ('refunded', 'Refunded'),
    ]

    customer = models.ForeignKey(
        'accounts.Customer',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='orders',
        help_text='Empty for guest orders.',
    )
    guest_name = models.CharField(max_length=50, blank=True)
    guest_contact = models.CharField(max_length=100, blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='received')
    payment_status = models.CharField(max_length=20, choices=PAYMENT_CHOICES, default='paid')
    total = models.DecimalField(max_digits=8, decimal_places=2)
    placed_at = models.DateTimeField(auto_now_add=True)
    estimated_wait_minutes = models.PositiveSmallIntegerField()
    pickup_time = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['placed_at']

    @property
    def order_number(self):
        """Order number shown to customers and staff: 001 to 999, then back to 001."""
        return f'{(self.pk - 1) % 999 + 1:03d}'

    def __str__(self):
        return f'Order #{self.order_number} ({self.get_status_display()})'


class OrderItem(models.Model):
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name='items')
    dish_id = models.PositiveIntegerField()
    dish_name = models.CharField(max_length=50)
    price_at_order = models.DecimalField(max_digits=6, decimal_places=2)
    quantity = models.PositiveSmallIntegerField()

    @property
    def line_total(self):
        return self.price_at_order * self.quantity

    def __str__(self):
        return f'{self.quantity} x {self.dish_name}'


class OrderItemChoice(models.Model):
    item = models.ForeignKey(OrderItem, on_delete=models.CASCADE, related_name='choices')
    group_name = models.CharField(max_length=30)
    option_name = models.CharField(max_length=30)

    def __str__(self):
        return f'{self.group_name}: {self.option_name}'
