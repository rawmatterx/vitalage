"""Billing actions: start a plan, finish Checkout, cancel, and Razorpay's webhook."""

import json
import logging

from django.conf import settings
from django.contrib import messages
from django.http import Http404, HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from identity.decorators import participant_required

from . import razorpay, services
from .models import Subscription
from .plans import PLANS, rupees

log = logging.getLogger(__name__)


@require_POST
@participant_required
def subscribe(request):
    code = request.POST.get("plan", "")
    if not services.payments_on() or code not in PLANS or not PLANS[code]["on_sale"]:
        raise Http404
    if services.current(request.user):
        messages.info(request, _("You already have a paid plan."))
        return redirect("billing")
    try:
        sub = services.start(request.user, code)
    except razorpay.RazorpayError:
        log.exception("Could not start checkout")
        messages.error(request, _("Payments could not be started just now. Please try again in a few minutes."))
        return redirect("billing")
    return redirect("checkout", pk=sub.pk)


@participant_required
def checkout(request, pk):
    sub = get_object_or_404(Subscription, pk=pk, account=request.user, status="created")
    if not services.payments_on() or sub.mode != services.mode():
        raise Http404
    return render(request, "payments/checkout.html", {
        "sub": sub, "plan": PLANS[sub.plan], "price": rupees(sub.amount),
        "key_id": settings.RAZORPAY_KEY_ID, "test_mode": sub.mode == "test",
        "email": request.user.email,
    })


@require_POST
@participant_required
def confirm(request):
    sub = services.confirm(request.user, request.POST.get("razorpay_payment_id", ""),
                           request.POST.get("razorpay_subscription_id", ""),
                           request.POST.get("razorpay_signature", ""))
    if sub is None:
        messages.error(request, _("We could not confirm that payment. If money left your account, it will show here within a few minutes, or Razorpay will refund it."))  # noqa: E501
    else:
        messages.success(request, _("Thank you. Your plan has started."))
    return redirect("billing")


@require_POST
@participant_required
def cancel(request):
    try:
        sub = services.cancel(request.user)
    except razorpay.RazorpayError:
        log.exception("Could not cancel")
        messages.error(request, _("Your plan could not be cancelled just now. Please try again in a few minutes."))
        return redirect("billing")
    if sub:
        messages.success(request, _("Your plan will not renew. You keep it until the end of the month you paid for."))
    return redirect("billing")


@csrf_exempt
@require_POST
def webhook(request):
    """Razorpay calls this after each charge, failure or cancellation.
    Every call must carry Razorpay's signature for the raw body."""
    raw = request.body
    if not razorpay.webhook_signature_ok(raw, request.headers.get("X-Razorpay-Signature", "")):
        return HttpResponseBadRequest("bad signature")
    try:
        payload = json.loads(raw.decode())
    except (UnicodeDecodeError, ValueError):
        return HttpResponseBadRequest("bad body")
    outcome = services.handle_webhook(request.headers.get("X-Razorpay-Event-Id", ""), payload)
    log.info("Razorpay webhook %s: %s", payload.get("event", ""), outcome)
    return HttpResponse(outcome)
