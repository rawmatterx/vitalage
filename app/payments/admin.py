from django.contrib import admin

from .models import GatewayPlan, Payment, Subscription, WebhookEvent


class ReadOnly(admin.ModelAdmin):
    """Razorpay is the record; these pages only show what it reported."""
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(Subscription)
class SubscriptionAdmin(ReadOnly):
    list_display = ("gateway_subscription_id", "plan", "mode", "status", "current_end", "created_at")
    list_filter = ("plan", "mode", "status")


@admin.register(Payment)
class PaymentAdmin(ReadOnly):
    list_display = ("gateway_payment_id", "amount", "status", "method", "paid_at")
    list_filter = ("status", "method")


admin.site.register(GatewayPlan, ReadOnly)
admin.site.register(WebhookEvent, ReadOnly)
