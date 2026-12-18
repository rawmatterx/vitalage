"""Tests for paid plans. Razorpay is never called: its answers are faked.

    DJANGO_DEBUG=1 python app/manage.py test payments
"""

import hashlib
import hmac
import json
from datetime import timedelta
from unittest import mock

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from core.tests import make_participant
from identity import privacy
from identity.models import Account

from . import services
from .models import GatewayPlan, Payment, Subscription

TEST_KEYS = dict(RAZORPAY_KEY_ID="rzp_test_abc", RAZORPAY_KEY_SECRET="keysecret",
                 RAZORPAY_WEBHOOK_SECRET="hooksecret", PAYMENTS_LIVE=False)


def sign(message, secret):
    return hmac.new(secret.encode(), message.encode() if isinstance(message, str) else message,
                    hashlib.sha256).hexdigest()


class FakeRazorpay:
    """Stands in for payments.razorpay._call and remembers what was asked."""
    def __init__(self):
        self.calls = []
        self.sub_status = "created"

    def __call__(self, method, path, body=None):
        self.calls.append((method, path, body))
        if path == "/plans":
            return {"id": "plan_%d" % len(self.calls)}
        if path == "/subscriptions":
            return {"id": "sub_%d" % len(self.calls), "status": "created"}
        if path.endswith("/cancel"):
            return {"id": path.split("/")[2], "status": "active" if body["cancel_at_cycle_end"] else "cancelled",
                    "current_end": int((timezone.now() + timedelta(days=20)).timestamp())}
        if method == "GET":
            return {"id": path.split("/")[2], "status": self.sub_status,
                    "current_end": int((timezone.now() + timedelta(days=30)).timestamp())}
        raise AssertionError(path)


class PaymentsTestCase(TestCase):
    def setUp(self):
        self.account = make_participant()
        self.client.force_login(self.account)
        self.fake = FakeRazorpay()
        patcher = mock.patch("payments.razorpay._call", self.fake)
        patcher.start()
        self.addCleanup(patcher.stop)


class SwitchTests(TestCase):
    def test_off_without_keys(self):
        self.assertFalse(services.payments_on())

    @override_settings(**TEST_KEYS)
    def test_test_key_turns_on_test_mode(self):
        self.assertEqual(services.mode(), "test")

    @override_settings(RAZORPAY_KEY_ID="rzp_live_abc", RAZORPAY_KEY_SECRET="s", PAYMENTS_LIVE=False)
    def test_live_key_needs_the_live_switch(self):
        self.assertIsNone(services.mode())

    @override_settings(RAZORPAY_KEY_ID="rzp_live_abc", RAZORPAY_KEY_SECRET="s", PAYMENTS_LIVE=True)
    def test_live_key_with_the_switch(self):
        self.assertEqual(services.mode(), "live")


class BillingWithoutPaymentsTests(PaymentsTestCase):
    def test_billing_shows_free_beta_and_no_buy_button(self):
        response = self.client.get(reverse("billing"))
        self.assertContains(response, "Free beta")
        self.assertNotContains(response, "Choose Plus")

    def test_payment_tables_are_not_read_while_payments_are_off(self):
        """So the live site keeps working before the payments migration has run."""
        boom = mock.Mock(side_effect=AssertionError("payment tables read"))
        with mock.patch("payments.services.current", boom), \
                mock.patch("payments.services.receipts", boom), \
                mock.patch("payments.services.cancel_all_now", boom):
            self.assertEqual(self.client.get(reverse("billing")).status_code, 200)
            privacy.delete_account(Account.objects.get(pk=self.account.pk))

    def test_subscribe_is_not_found(self):
        self.assertEqual(self.client.post(reverse("subscribe"), {"plan": "plus"}).status_code, 404)
        self.assertEqual(self.fake.calls, [])


@override_settings(**TEST_KEYS)
class CheckoutTests(PaymentsTestCase):
    def test_billing_offers_plus_and_says_test_mode(self):
        response = self.client.get(reverse("billing"))
        self.assertContains(response, "Choose Plus")
        self.assertContains(response, "Test mode")
        self.assertContains(response, "Coming soon")   # Family is not on sale yet

    def test_plans_page_links_to_billing(self):
        response = self.client.get(reverse("plans"))
        self.assertContains(response, "Choose a plan")
        self.assertContains(response, reverse("billing"))

    def test_choosing_plus_makes_plan_and_subscription_then_checkout(self):
        response = self.client.post(reverse("subscribe"), {"plan": "plus"})
        sub = Subscription.objects.get()
        self.assertRedirects(response, reverse("checkout", args=[sub.pk]))
        plan_call = self.fake.calls[0]
        self.assertEqual(plan_call[2]["item"], {"name": "Vitalage Plus", "amount": 19900, "currency": "INR"})
        self.assertEqual(plan_call[2]["period"], "monthly")
        self.assertEqual(self.fake.calls[1][2]["plan_id"], GatewayPlan.objects.get().gateway_plan_id)
        self.assertEqual((sub.plan, sub.mode, sub.amount, sub.status), ("plus", "test", 19900, "created"))
        page = self.client.get(reverse("checkout", args=[sub.pk]))
        self.assertContains(page, "checkout.razorpay.com/v1/checkout.js")
        self.assertContains(page, sub.gateway_subscription_id)
        self.assertContains(page, "rzp_test_abc")
        self.assertNotContains(page, "keysecret")

    def test_plan_is_made_once_and_open_checkout_reused(self):
        self.client.post(reverse("subscribe"), {"plan": "plus"})
        self.client.post(reverse("subscribe"), {"plan": "plus"})
        self.assertEqual(GatewayPlan.objects.count(), 1)
        self.assertEqual(Subscription.objects.count(), 1)
        self.assertEqual(len(self.fake.calls), 2)

    def test_family_and_unknown_plans_cannot_be_bought(self):
        for plan in ("family", "gold", ""):
            self.assertEqual(self.client.post(reverse("subscribe"), {"plan": plan}).status_code, 404)
        self.assertEqual(self.fake.calls, [])

    def test_someone_else_cannot_open_my_checkout(self):
        self.client.post(reverse("subscribe"), {"plan": "plus"})
        sub = Subscription.objects.get()
        other = make_participant("q@example.com")
        self.client.force_login(other)
        self.assertEqual(self.client.get(reverse("checkout", args=[sub.pk])).status_code, 404)

    def test_needs_sign_in(self):
        self.client.logout()
        self.assertEqual(self.client.post(reverse("subscribe"), {"plan": "plus"}).status_code, 302)
        self.assertEqual(self.fake.calls, [])

    def test_razorpay_down_shows_a_message(self):
        from payments.razorpay import RazorpayError
        with mock.patch("payments.razorpay._call", side_effect=RazorpayError("down")):
            response = self.client.post(reverse("subscribe"), {"plan": "plus"}, follow=True)
        self.assertContains(response, "could not be started")
        self.assertFalse(Subscription.objects.exists())


@override_settings(**TEST_KEYS)
class ConfirmTests(PaymentsTestCase):
    def setUp(self):
        super().setUp()
        self.client.post(reverse("subscribe"), {"plan": "plus"})
        self.sub = Subscription.objects.get()

    def post(self, signature=None, sub_id=None):
        sub_id = sub_id or self.sub.gateway_subscription_id
        signature = signature or sign("pay_1|" + self.sub.gateway_subscription_id, "keysecret")
        return self.client.post(reverse("payment_confirm"), {
            "razorpay_payment_id": "pay_1", "razorpay_subscription_id": sub_id,
            "razorpay_signature": signature}, follow=True)

    def test_good_signature_starts_the_plan(self):
        self.fake.sub_status = "active"
        response = self.post()
        self.assertContains(response, "Your plan has started")
        self.sub.refresh_from_db()
        self.assertEqual(self.sub.status, "active")
        self.assertIsNotNone(self.sub.current_end)
        self.assertEqual(services.current_plan(self.account), "plus")
        self.assertContains(response, "Vitalage Plus")
        self.assertContains(response, "Cancel renewal")
        self.assertNotContains(response, "Choose Plus")

    def test_bad_signature_changes_nothing(self):
        response = self.post(signature="0" * 64)
        self.assertContains(response, "could not confirm")
        self.sub.refresh_from_db()
        self.assertEqual(self.sub.status, "created")
        self.assertEqual(services.current_plan(self.account), "basic")

    def test_signature_for_another_subscription_is_refused(self):
        response = self.post(sub_id="sub_someone_else",
                             signature=sign("pay_1|sub_someone_else", "keysecret"))
        self.assertContains(response, "could not confirm")
        self.assertEqual(services.current_plan(self.account), "basic")

    def test_razorpay_down_after_payment_still_starts_the_plan(self):
        from payments.razorpay import RazorpayError
        with mock.patch("payments.razorpay._call", side_effect=RazorpayError("down")):
            self.post()
        self.sub.refresh_from_db()
        self.assertEqual(self.sub.status, "authenticated")
        self.assertEqual(services.current_plan(self.account), "plus")

    def test_cancel_keeps_the_plan_to_the_end_of_the_month(self):
        self.fake.sub_status = "active"
        self.post()
        response = self.client.post(reverse("cancel_plan"), follow=True)
        self.assertContains(response, "will not renew")
        self.assertEqual(self.fake.calls[-1][2], {"cancel_at_cycle_end": 1})
        self.sub.refresh_from_db()
        self.assertTrue(self.sub.cancel_at_cycle_end)
        self.assertEqual(services.current_plan(self.account), "plus")

    def test_deleting_the_account_stops_charges_at_once(self):
        self.fake.sub_status = "active"
        self.post()
        privacy.delete_account(Account.objects.get(pk=self.account.pk))
        self.assertEqual(self.fake.calls[-1][2], {"cancel_at_cycle_end": 0})
        self.sub.refresh_from_db()
        self.assertEqual(self.sub.status, "cancelled")


@override_settings(**TEST_KEYS)
class WebhookTests(PaymentsTestCase):
    def setUp(self):
        super().setUp()
        self.sub = Subscription.objects.create(account=self.account, plan="plus", mode="test",
                                               amount=19900, gateway_subscription_id="sub_A",
                                               status="authenticated")
        self.n = 0

    def send(self, event, status, created_at=1767000000, payment=None, secret="hooksecret", event_id=None):
        self.n += 1
        payload = {"entity": "event", "event": event, "created_at": created_at,
                   "payload": {"subscription": {"entity": {
                       "id": "sub_A", "status": status, "current_end": created_at + 30 * 86400}}}}
        if payment:
            payload["payload"]["payment"] = {"entity": payment}
        body = json.dumps(payload).encode()
        return self.client.post(reverse("razorpay_webhook"), body, content_type="application/json",
                                HTTP_X_RAZORPAY_SIGNATURE=sign(body, secret),
                                HTTP_X_RAZORPAY_EVENT_ID=event_id or "evt_%d" % self.n)

    def test_charge_records_a_receipt(self):
        response = self.send("subscription.charged", "active", payment={
            "id": "pay_9", "amount": 19900, "currency": "INR", "status": "captured",
            "method": "upi", "created_at": 1767000000})
        self.assertEqual(response.content, b"applied")
        self.sub.refresh_from_db()
        self.assertEqual(self.sub.status, "active")
        payment = Payment.objects.get()
        self.assertEqual((payment.amount, payment.method, payment.rupees), (19900, "upi", "199"))
        self.client.force_login(self.account)
        self.assertContains(self.client.get(reverse("billing")), "pay_9")

    def test_wrong_signature_is_refused(self):
        self.assertEqual(self.send("subscription.halted", "halted", secret="wrong").status_code, 400)
        self.sub.refresh_from_db()
        self.assertEqual(self.sub.status, "authenticated")

    def test_no_csrf_token_needed(self):
        from django.test import Client
        self.client = Client(enforce_csrf_checks=True)
        self.assertEqual(self.send("subscription.activated", "active").status_code, 200)

    def test_same_event_twice_is_applied_once(self):
        self.send("subscription.activated", "active", event_id="evt_same")
        self.assertEqual(self.send("subscription.halted", "halted", event_id="evt_same").content, b"duplicate")
        self.sub.refresh_from_db()
        self.assertEqual(self.sub.status, "active")

    def test_older_event_does_not_undo_a_newer_one(self):
        self.send("subscription.cancelled", "cancelled", created_at=1767000500)
        self.send("subscription.charged", "active", created_at=1767000000)
        self.sub.refresh_from_db()
        self.assertEqual(self.sub.status, "cancelled")

    def test_halted_ends_the_plan(self):
        self.send("subscription.halted", "halted")
        self.assertEqual(services.current_plan(self.account), "basic")

    def test_unknown_subscription_is_ignored(self):
        self.sub.delete()
        self.assertEqual(self.send("subscription.charged", "active").content, b"unknown")

    def test_get_is_not_allowed(self):
        self.assertEqual(self.client.get(reverse("razorpay_webhook")).status_code, 405)


class BengaliTests(PaymentsTestCase):
    @override_settings(**TEST_KEYS)
    def test_billing_in_bengali(self):
        self.client.cookies["django_language"] = "bn"
        response = self.client.get(reverse("billing"))
        self.assertNotContains(response, "Choose Plus")
        self.assertNotContains(response, "Test mode")
