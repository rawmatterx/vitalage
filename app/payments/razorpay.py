"""A small Razorpay client: just the calls Vitalage needs, using Python's own
urllib, so no extra package is installed.

Docs: https://razorpay.com/docs/api/payments/subscriptions/
"""

import base64
import hashlib
import hmac
import json
import urllib.error
import urllib.request

from django.conf import settings

API = "https://api.razorpay.com/v1"
TIMEOUT = 15   # seconds


class RazorpayError(Exception):
    """Razorpay could not be reached, or said no."""


def _call(method, path, body=None):
    auth = base64.b64encode(
        ("%s:%s" % (settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET)).encode()).decode()
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(API + path, data=data, method=method, headers={
        "Authorization": "Basic " + auth, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            return json.loads(response.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        try:
            detail = json.loads(e.read().decode()).get("error", {}).get("description", "")
        except Exception:
            detail = ""
        raise RazorpayError("Razorpay said %s %s" % (e.code, detail)) from e
    except (urllib.error.URLError, TimeoutError, ValueError) as e:
        raise RazorpayError("Could not reach Razorpay") from e


def create_plan(name, amount_paise):
    return _call("POST", "/plans", {
        "period": "monthly", "interval": 1,
        "item": {"name": name, "amount": amount_paise, "currency": "INR"},
    })


def create_subscription(plan_id, notes, expire_by):
    return _call("POST", "/subscriptions", {
        "plan_id": plan_id,
        "total_count": 120,          # up to 10 years of monthly charges; cancel any time
        "customer_notify": True,     # Razorpay emails the customer about each charge
        "expire_by": expire_by,      # the first payment must be made before this
        "notes": notes,
    })


def fetch_subscription(subscription_id):
    return _call("GET", "/subscriptions/%s" % subscription_id)


def cancel_subscription(subscription_id, at_cycle_end):
    return _call("POST", "/subscriptions/%s/cancel" % subscription_id,
                 {"cancel_at_cycle_end": 1 if at_cycle_end else 0})


def _sign(message, secret):
    return hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()


def checkout_signature_ok(payment_id, subscription_id, signature):
    """The signature Checkout returns after the first payment. subscription_id
    must be the one we saved, never the one the browser sent back."""
    if not (payment_id and subscription_id and signature and settings.RAZORPAY_KEY_SECRET):
        return False
    expected = _sign(("%s|%s" % (payment_id, subscription_id)).encode(),
                     settings.RAZORPAY_KEY_SECRET)
    return hmac.compare_digest(expected, signature)


def webhook_signature_ok(raw_body, signature):
    """Razorpay signs the raw webhook body with the webhook secret."""
    if not (signature and settings.RAZORPAY_WEBHOOK_SECRET):
        return False
    return hmac.compare_digest(_sign(raw_body, settings.RAZORPAY_WEBHOOK_SECRET), signature)
