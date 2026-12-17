"""What Vitalage keeps about paid plans. No card or UPI details are ever
stored: Razorpay holds those. Only Razorpay's own IDs, plan, status, dates
and amounts are kept here."""

from django.conf import settings
from django.db import models
from django.utils import timezone

MODES = [("test", "Test"), ("live", "Live")]


class GatewayPlan(models.Model):
    """A plan created at Razorpay (one per plan, price and test/live mode)."""
    code = models.CharField(max_length=20)                 # "plus" or "family"
    mode = models.CharField(max_length=4, choices=MODES)
    amount = models.PositiveIntegerField()                 # paise
    gateway_plan_id = models.CharField(max_length=40, unique=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        unique_together = [("code", "mode", "amount")]

    def __str__(self):
        return "%s %s ₹%s" % (self.code, self.mode, self.amount // 100)


class Subscription(models.Model):
    """One person's monthly plan at Razorpay.

    created: checkout opened, not paid yet. authenticated: UPI AutoPay or card
    mandate set up. active: being charged each month. pending: a charge failed
    and Razorpay is retrying. halted: retries ran out. cancelled, completed,
    expired, paused: not charging."""
    STATUSES = [(s, s) for s in ("created", "authenticated", "active", "pending", "halted",
                                 "cancelled", "completed", "expired", "paused")]
    # Kept (without the account) if the account is deleted, for the money records.
    account = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                on_delete=models.SET_NULL, related_name="subscriptions")
    plan = models.CharField(max_length=20)
    mode = models.CharField(max_length=4, choices=MODES)
    amount = models.PositiveIntegerField()                 # paise, per month
    gateway_subscription_id = models.CharField(max_length=40, unique=True)
    status = models.CharField(max_length=20, choices=STATUSES, default="created")
    current_end = models.DateTimeField(null=True, blank=True)   # end of the paid month
    cancel_at_cycle_end = models.BooleanField(default=False)
    last_event_at = models.DateTimeField(null=True, blank=True)  # newest Razorpay update applied
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return "%s %s (%s)" % (self.plan, self.status, self.gateway_subscription_id)


class Payment(models.Model):
    """One payment Razorpay reported on a subscription (each month's charge)."""
    subscription = models.ForeignKey(Subscription, on_delete=models.CASCADE,
                                     related_name="payments")
    gateway_payment_id = models.CharField(max_length=40, unique=True)
    amount = models.PositiveIntegerField()                 # paise
    currency = models.CharField(max_length=3, default="INR")
    status = models.CharField(max_length=20)               # captured, failed, ...
    method = models.CharField(max_length=20, blank=True)   # upi, card, emandate
    paid_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-paid_at"]

    @property
    def rupees(self):
        from .plans import rupees
        return rupees(self.amount)


class WebhookEvent(models.Model):
    """Razorpay may send the same event twice; each is applied once."""
    event_id = models.CharField(max_length=60, unique=True)
    event = models.CharField(max_length=60)
    received_at = models.DateTimeField(default=timezone.now)
