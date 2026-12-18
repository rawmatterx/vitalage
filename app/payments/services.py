"""Plans and subscriptions: everything between the Billing page and Razorpay.

Payments are switched on by three environment variables set in Vercel:
RAZORPAY_KEY_ID, RAZORPAY_KEY_SECRET and RAZORPAY_WEBHOOK_SECRET. A test key
(rzp_test_...) moves no real money. A live key (rzp_live_...) is ignored
unless PAYMENTS_LIVE=1 is also set, so live payments are always a deliberate
switch.
"""

import logging
from datetime import datetime, timedelta, timezone as dt_timezone

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from identity.models import AuditLog

from . import razorpay
from .models import GatewayPlan, Payment, Subscription, WebhookEvent
from .plans import PLANS

log = logging.getLogger(__name__)

# The person has the plan in these states (pending = a charge failed, Razorpay is retrying).
PAYING = ("authenticated", "active", "pending")
# Razorpay will never charge again in these states.
FINISHED = ("cancelled", "completed", "expired", "halted")
CHECKOUT_HOURS = 24   # an unpaid checkout can be finished for this long


def mode():
    """'test', 'live', or None when no usable key is set."""
    key = settings.RAZORPAY_KEY_ID or ""
    if not (key and settings.RAZORPAY_KEY_SECRET):
        return None
    if key.startswith("rzp_test_"):
        return "test"
    if key.startswith("rzp_live_") and settings.PAYMENTS_LIVE:
        return "live"
    return None


def payments_on():
    return mode() is not None


def _when(unix):
    return datetime.fromtimestamp(int(unix), tz=dt_timezone.utc) if unix else None


def gateway_plan(code):
    """The Razorpay plan ID for this plan, price and mode, made on first use."""
    info = PLANS[code]
    m = mode()
    found = GatewayPlan.objects.filter(code=code, mode=m, amount=info["amount"]).first()
    if found:
        return found.gateway_plan_id
    made = razorpay.create_plan(info["name"], info["amount"])
    try:
        GatewayPlan.objects.create(code=code, mode=m, amount=info["amount"],
                                   gateway_plan_id=made["id"])
    except IntegrityError:   # two people at once: use the one saved first
        return GatewayPlan.objects.get(code=code, mode=m, amount=info["amount"]).gateway_plan_id
    return made["id"]


def current(account):
    """The subscription that gives this person a paid plan now, or None."""
    now = timezone.now()
    for sub in Subscription.objects.filter(account=account).exclude(status="created"):
        if sub.status in PAYING:
            return sub
        if sub.current_end and sub.current_end > now and sub.status == "cancelled":
            return sub   # cancelled, but the month they paid for has not ended
    return None


def current_plan(account):
    """'plus', 'family' or 'basic'. Nothing is locked by this yet: the beta stays free."""
    sub = current(account)
    return sub.plan if sub else "basic"


def start(account, code):
    """Make (or reuse) an unpaid Razorpay subscription for Checkout to open."""
    if code not in PLANS or not PLANS[code]["on_sale"] or not payments_on():
        raise ValueError("plan not for sale")
    m = mode()
    recent = timezone.now() - timedelta(hours=CHECKOUT_HOURS - 1)
    open_one = Subscription.objects.filter(account=account, plan=code, mode=m, status="created",
                                           amount=PLANS[code]["amount"],
                                           created_at__gte=recent).first()
    if open_one:
        return open_one
    expire_by = int((timezone.now() + timedelta(hours=CHECKOUT_HOURS)).timestamp())
    made = razorpay.create_subscription(gateway_plan(code), {"account": str(account.pk),
                                                             "plan": code}, expire_by)
    sub = Subscription.objects.create(account=account, plan=code, mode=m,
                                      amount=PLANS[code]["amount"],
                                      gateway_subscription_id=made["id"],
                                      status=made.get("status") or "created")
    AuditLog.record(account, "plan_checkout_opened", sub.gateway_subscription_id)
    return sub


def _apply_entity(sub, entity, event_time=None):
    """Copy Razorpay's view of a subscription onto ours. An update older than
    the newest one already applied is skipped (webhooks can arrive out of order)."""
    if event_time and sub.last_event_at and event_time < sub.last_event_at:
        return
    status = entity.get("status")
    if status in dict(Subscription.STATUSES):
        sub.status = status
    if entity.get("current_end"):
        sub.current_end = _when(entity["current_end"])
    if status in FINISHED and status != "cancelled":
        sub.cancel_at_cycle_end = False
    if event_time:
        sub.last_event_at = event_time
    sub.save()


def _record_payment(sub, entity):
    if not entity or not entity.get("id"):
        return
    Payment.objects.update_or_create(gateway_payment_id=entity["id"], defaults={
        "subscription": sub, "amount": int(entity.get("amount") or 0),
        "currency": entity.get("currency") or "INR", "status": entity.get("status") or "",
        "method": entity.get("method") or "", "paid_at": _when(entity.get("created_at")) or timezone.now(),
    })


def refresh(sub):
    """Ask Razorpay for the latest state. Best effort: a failure changes nothing."""
    try:
        _apply_entity(sub, razorpay.fetch_subscription(sub.gateway_subscription_id))
    except (razorpay.RazorpayError, KeyError, TypeError, ValueError):
        log.warning("Could not refresh subscription %s", sub.pk)


def confirm(account, payment_id, subscription_id, signature):
    """After Checkout: check the signature against the subscription we saved for
    this person. Returns the subscription, or None if anything does not match."""
    sub = Subscription.objects.filter(account=account, gateway_subscription_id=subscription_id).first()
    if not sub or not razorpay.checkout_signature_ok(payment_id, sub.gateway_subscription_id, signature):
        return None
    if sub.status == "created":
        sub.status = "authenticated"
        sub.save()
    AuditLog.record(account, "plan_started", sub.gateway_subscription_id)
    refresh(sub)
    return sub


def cancel(account):
    """Stop the renewal. The person keeps the plan until the paid month ends."""
    sub = current(account)
    if not sub or sub.status not in PAYING or sub.cancel_at_cycle_end:
        return sub
    entity = razorpay.cancel_subscription(sub.gateway_subscription_id, at_cycle_end=True)
    sub.cancel_at_cycle_end = True
    sub.save()
    if entity:
        try:
            _apply_entity(sub, entity)
        except (KeyError, TypeError, ValueError):
            pass
    AuditLog.record(account, "plan_cancelled", sub.gateway_subscription_id)
    return sub


def cancel_all_now(account):
    """When an account is deleted: stop every charge at once, so nobody is
    billed for an account that no longer exists. Returns how many could not be
    stopped (so the caller can log it for a person to follow up)."""
    failed = 0
    for sub in Subscription.objects.filter(account=account).exclude(status__in=FINISHED):
        if sub.status == "created":
            sub.status = "expired"
            sub.save()
            continue
        try:
            _apply_entity(sub, razorpay.cancel_subscription(sub.gateway_subscription_id,
                                                            at_cycle_end=False))
            sub.status = "cancelled"
            sub.save()
        except (razorpay.RazorpayError, KeyError, TypeError, ValueError):
            failed += 1
            log.error("Could not cancel subscription %s for a deleted account", sub.pk)
    return failed


def handle_webhook(event_id, payload):
    """Apply one Razorpay webhook. Returns a short word for the log."""
    event = payload.get("event", "")
    if event_id:
        try:
            with transaction.atomic():
                WebhookEvent.objects.create(event_id=event_id, event=event)
        except IntegrityError:
            return "duplicate"
    if not event.startswith("subscription."):
        return "ignored"
    entity = (payload.get("payload", {}).get("subscription", {}) or {}).get("entity") or {}
    sub = Subscription.objects.filter(gateway_subscription_id=entity.get("id", "")).first()
    if not sub:
        return "unknown"
    _apply_entity(sub, entity, _when(payload.get("created_at")))
    payment = (payload.get("payload", {}).get("payment", {}) or {}).get("entity")
    _record_payment(sub, payment)
    return "applied"


def receipts(account):
    return Payment.objects.filter(subscription__account=account, status="captured")
