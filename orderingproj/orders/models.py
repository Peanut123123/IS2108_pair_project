from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone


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
    pickup_time = models.DateTimeField(
        null=True,
        blank=True,
        help_text='When the customer will collect the order (ASAP = placed time + estimated wait).',
    )
    pickup_asap = models.BooleanField(
        default=True,
        help_text='True if the customer chose "as soon as possible", False for a later pickup time.',
    )
    kitchen_start_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text='When the kitchen should start this order: pickup time minus (5 minutes + time to make the items).',
    )
    actual_ready_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text='Set automatically when staff mark the order ready. Used to check the ready-time model (AD-11).',
    )

    class Meta:
        # Kitchen priority: orders that should be started first come first.
        ordering = ['kitchen_start_at', 'placed_at']

    def save(self, *args, **kwargs):
        # Record when the order first becomes ready, whichever view changes the status.
        if self.status == 'ready' and self.actual_ready_at is None:
            self.actual_ready_at = timezone.now()
            update_fields = kwargs.get('update_fields')
            if update_fields is not None:
                kwargs['update_fields'] = set(update_fields) | {'actual_ready_at'}
        super().save(*args, **kwargs)

    @property
    def can_cancel(self):
        """SF-17: customers may cancel only until the kitchen starts preparing it,
        i.e. while staff have not yet moved it past 'Received' in the order queue."""
        return self.status == 'received'

    @property
    def actual_ready_minutes(self):
        """Minutes from placing the order to it being ready, or None if not ready yet."""
        if self.actual_ready_at is None:
            return None
        return round((self.actual_ready_at - self.placed_at).total_seconds() / 60, 1)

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
    quantity = models.PositiveSmallIntegerField(default=1, help_text='Number of portions of this option.')

    def __str__(self):
        portions = f' x{self.quantity}' if self.quantity > 1 else ''
        return f'{self.group_name}: {self.option_name}{portions}'


class Review(models.Model):
    """A customer's rating of a collected order (SF-14). One review per order.
    Staff can hide inappropriate reviews by setting is_visible to False (AD-10)."""

    order = models.OneToOneField(Order, on_delete=models.CASCADE, related_name='review')
    rating = models.PositiveSmallIntegerField(validators=[MinValueValidator(1), MaxValueValidator(5)])
    comment = models.TextField(blank=True, max_length=1000)
    created_at = models.DateTimeField(auto_now_add=True)
    is_visible = models.BooleanField(default=True)

    class Meta:
        ordering = ['-created_at']

    @property
    def stars(self):
        return '\u2605' * self.rating + '\u2606' * (5 - self.rating)

    def __str__(self):
        return f'Order #{self.order.order_number}: {self.rating}/5'


class SupportRequest(models.Model):
    """After-sale support request on a collected order (SF-15).

    The customer picks a category, the item it is about (or the whole order)
    and describes the problem. Staff reply and resolve it in the admin panel
    (AD-10): set staff_reply, resolution and status = 'resolved'.
    """

    MISSING_ITEM = 'missing_item'
    WRONG_ITEM = 'wrong_item'
    QUALITY = 'quality'
    OTHER = 'other'
    CATEGORY_CHOICES = [
        (MISSING_ITEM, 'Missing item'),
        (WRONG_ITEM, 'Wrong item'),
        (QUALITY, 'Quality problem'),
        (OTHER, 'Other'),
    ]

    PENDING = 'pending'
    RESOLVED = 'resolved'
    STATUS_CHOICES = [
        (PENDING, 'Pending'),
        (RESOLVED, 'Resolved'),
    ]

    RESOLUTION_CHOICES = [
        ('refund', 'Refund'),
        ('replacement', 'Replacement'),
        ('no_action', 'No action needed'),
    ]

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name='support_requests')
    item = models.ForeignKey(
        OrderItem, on_delete=models.SET_NULL, null=True, blank=True, related_name='support_requests',
        help_text='The item the problem is about. Empty means the whole order.',
    )
    category = models.CharField(max_length=20, choices=CATEGORY_CHOICES)
    other_detail = models.CharField(
        max_length=100, blank=True,
        help_text='Short description of the problem type, required when the category is Other.',
    )
    description = models.TextField(max_length=1000, help_text='What went wrong, in the customer\'s words.')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=PENDING)
    staff_reply = models.TextField(blank=True, help_text='Shown to the customer.')
    resolution = models.CharField(max_length=20, choices=RESOLUTION_CHOICES, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']

    def save(self, *args, **kwargs):
        # Record when the request is first resolved, whichever view resolves it.
        if self.status == self.RESOLVED and self.resolved_at is None:
            self.resolved_at = timezone.now()
            update_fields = kwargs.get('update_fields')
            if update_fields is not None:
                kwargs['update_fields'] = set(update_fields) | {'resolved_at'}
        super().save(*args, **kwargs)

    @property
    def category_label(self):
        """'Other: arrived late' for Other, otherwise the category name."""
        if self.category == self.OTHER and self.other_detail:
            return f'Other: {self.other_detail}'
        return self.get_category_display()

    def __str__(self):
        return f'Order #{self.order.order_number}: {self.category_label} ({self.get_status_display()})'
