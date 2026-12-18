"""Tests for invites, sign-in codes, consent and About you. Run from the repo folder with:

    DJANGO_DEBUG=1 python app/manage.py test identity
"""

import json
import re
from datetime import timedelta
from io import StringIO

from django.core import mail
from django.core.management import call_command
from django.db import connection
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from research.models import Participant

from .models import (CODE_ATTEMPTS, Account, AuditLog, ConsentRecord, ConsentVersion, Invite,
                     PersonLink, SignInCode)


def code_from_last_email():
    return re.search(r"\b(\d{6})\b", mail.outbox[-1].body).group(1)


class InviteTests(TestCase):
    def test_invite_command_emails_a_working_link(self):
        call_command("invite", "Person@Example.com", stdout=StringIO())
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["Person@Example.com"])
        path = re.search(r"https?://[^/\s]+(/join/\S+/)", mail.outbox[0].body).group(1)
        self.assertEqual(self.client.get(path).status_code, 200)

    def test_start_signs_the_person_in_and_goes_to_setup(self):
        _invite, token = Invite.create("p@example.com")
        response = self.client.post(reverse("welcome", args=[token]))
        self.assertRedirects(response, reverse("setup"))
        account = Account.objects.for_email("P@example.com ")
        self.assertIsNotNone(account)
        self.assertEqual(int(self.client.session["_auth_user_id"]), account.pk)

    def test_a_link_works_only_once(self):
        _invite, token = Invite.create("p@example.com")
        self.client.post(reverse("welcome", args=[token]))
        self.client.logout()
        self.assertEqual(self.client.get(reverse("welcome", args=[token])).status_code, 404)

    def test_an_old_link_does_not_work(self):
        invite, token = Invite.create("p@example.com")
        invite.expires_at = timezone.now() - timedelta(minutes=1)
        invite.save()
        response = self.client.get(reverse("welcome", args=[token]))
        self.assertEqual(response.status_code, 404)
        self.assertContains(response, "does not work", status_code=404)

    def test_a_made_up_link_does_not_work(self):
        self.assertEqual(self.client.get(reverse("welcome", args=["nonsense"])).status_code, 404)

    def test_bengali_invite_sets_the_language(self):
        _invite, token = Invite.create("p@example.com", language="bn")
        response = self.client.get(reverse("welcome", args=[token]))
        self.assertEqual(response.cookies["django_language"].value, "bn")
        self.assertContains(response, 'lang="bn"')

    def test_email_is_not_stored_in_plain_text(self):
        Invite.create("secret.person@example.com")
        Account.objects.create_user("secret.person@example.com")
        with connection.cursor() as cursor:
            for table in ("identity_invite", "identity_account"):
                cursor.execute("SELECT * FROM %s" % table)
                self.assertNotIn("secret.person", str(cursor.fetchall()))


class SignInTests(TestCase):
    def setUp(self):
        self.account = Account.objects.create_user("p@example.com")

    def ask_for_code(self, email="p@example.com"):
        return self.client.post(reverse("signin"), {"email": email})

    def test_right_code_signs_in(self):
        self.ask_for_code()
        response = self.client.post(reverse("signin_code"), {"code": code_from_last_email()})
        self.assertRedirects(response, reverse("setup"))
        self.assertTrue(AuditLog.objects.filter(action="signin", actor=self.account).exists())

    def test_wrong_code_does_not(self):
        self.ask_for_code()
        good = code_from_last_email()
        bad = "%06d" % ((int(good) + 1) % 1_000_000)
        response = self.client.post(reverse("signin_code"), {"code": bad})
        self.assertContains(response, "That code did not work")
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_code_stops_working_after_too_many_tries(self):
        self.ask_for_code()
        good = code_from_last_email()
        bad = "%06d" % ((int(good) + 1) % 1_000_000)
        for _ in range(CODE_ATTEMPTS):
            self.client.post(reverse("signin_code"), {"code": bad})
        response = self.client.post(reverse("signin_code"), {"code": good})
        self.assertContains(response, "That code did not work")

    def test_a_code_works_once(self):
        self.ask_for_code()
        code = code_from_last_email()
        self.assertTrue(SignInCode.verify(self.account, code))
        self.assertFalse(SignInCode.verify(self.account, code))

    def test_mail_failure_shows_a_message_not_an_error_page(self):
        from unittest import mock
        with mock.patch("identity.views.send_code", side_effect=TimeoutError("no mail server")):
            response = self.client.post(reverse("signin"), {"email": "p@example.com"})
        self.assertEqual(response.status_code, 503)
        self.assertContains(response, "could not send the email", status_code=503)
        self.assertIsNone(self.client.session.get("signin_account"))

    def test_new_email_signs_up(self):
        """Open sign-up: a new email gets an account and a code, then Setup."""
        known = self.ask_for_code("p@example.com")
        new = self.ask_for_code("New.Person@example.com")
        self.assertEqual(known["Location"], new["Location"])
        self.assertEqual(len(mail.outbox), 2)
        self.assertEqual(mail.outbox[-1].to, ["new.person@example.com"])
        account = Account.objects.for_email("new.person@example.com")
        self.assertEqual(account.role, "participant")
        self.assertFalse(ConsentRecord.has_access(account))
        response = self.client.post(reverse("signin_code"), {"code": code_from_last_email()})
        self.assertRedirects(response, reverse("setup"))
        self.assertEqual(int(self.client.session["_auth_user_id"]), account.pk)

    def test_code_page_names_the_email(self):
        self.ask_for_code()
        self.assertContains(self.client.get(reverse("signin_code")), "p@example.com")

    def test_deleted_account_cannot_sign_in_but_can_start_again(self):
        from .privacy import delete_account
        delete_account(self.account)
        self.ask_for_code("p@example.com")
        fresh = Account.objects.for_email("p@example.com")
        self.assertNotEqual(fresh.pk, self.account.pk)

    def test_too_many_code_requests(self):
        for _ in range(8):
            self.ask_for_code()
        self.assertEqual(len(mail.outbox), 5)


class SetupTests(TestCase):
    """The one-screen Setup: agreements plus About you."""

    def setUp(self):
        self.account = Account.objects.create_user("p@example.com")
        self.client.force_login(self.account)

    def post(self, **extra):
        data = {"birth_date": "1968-03-15", "sex": "female", "smoking": "never", "terms": "on"}
        data.update(extra)
        return self.client.post(reverse("setup"), {k: v for k, v in data.items() if v is not None})

    def test_old_addresses_go_to_setup(self):
        self.assertRedirects(self.client.get(reverse("consent")), reverse("setup"))
        self.assertRedirects(self.client.get(reverse("about")), reverse("setup"))

    def test_draft_terms_are_shown_with_a_warning(self):
        response = self.client.get(reverse("setup"))
        self.assertContains(response, "draft wording")
        self.assertContains(response, reverse("terms"))
        self.assertContains(self.client.get(reverse("terms")), "VitalAge estimates your internal age")

    def test_must_agree_to_the_terms(self):
        response = self.post(terms=None)
        self.assertContains(response, "You need to agree")
        self.assertFalse(ConsentRecord.objects.exists())
        self.assertFalse(PersonLink.objects.exists())

    def test_research_is_optional_and_recorded_separately(self):
        response = self.post()
        self.assertRedirects(response, reverse("my_dashboard"), fetch_redirect_response=False)
        self.assertEqual(list(ConsentRecord.objects.values_list("purpose", flat=True)), ["terms"])
        self.assertTrue(ConsentRecord.has_access(self.account))
        self.assertFalse(ConsentRecord.in_research(self.account))
        record = ConsentRecord.objects.get()
        self.assertEqual(record.consent_version.version, "0.1-draft")

    def test_research_box_adds_research_consent(self):
        self.post(research="on")
        self.assertEqual(sorted(ConsentRecord.objects.values_list("purpose", flat=True)),
                         ["research", "terms"])
        self.assertTrue(ConsentRecord.in_research(self.account))

    def test_about_you_splits_the_data(self):
        self.post()
        link = PersonLink.objects.get(account=self.account)
        self.assertEqual(link.birth_date.isoformat(), "1968-03-15")
        self.assertNotIn("1968", link.birth_date_encrypted)
        person = Participant.objects.get(participant_id=link.participant_id)
        self.assertEqual((person.birth_year, person.sex, person.smoking), (1968, "female", "never"))

    def test_research_store_holds_no_email_or_dates(self):
        self.post(sex="male", smoking="former")
        fields = {f.name for f in Participant._meta.get_fields()}
        self.assertFalse(fields & {"email", "email_hash", "birth_date", "account", "name"})
        with connection.cursor() as cursor:
            cursor.execute("SELECT * FROM research_participant")
            row = str(cursor.fetchall())
        self.assertNotIn("example.com", row)
        self.assertNotIn("1968-03-15", row)

    def test_under_18_is_refused(self):
        year = timezone.now().year - 10
        response = self.post(birth_date="%d-01-01" % year)
        self.assertContains(response, "18 or older")
        self.assertFalse(Participant.objects.exists())
        self.assertFalse(ConsentRecord.objects.exists())

    def test_sex_must_be_chosen(self):
        response = self.post(sex="")
        self.assertContains(response, "This field is required")
        self.assertFalse(PersonLink.objects.exists())

    def test_pilot_participant_without_about_only_sees_about(self):
        version = ConsentVersion.current("en")
        ConsentRecord.objects.create(account=self.account, consent_version=version,
                                     purpose="pilot_research")
        response = self.client.get(reverse("setup"))
        self.assertNotContains(response, 'name="terms"')
        self.client.post(reverse("setup"), {"birth_date": "1968-03-15", "sex": "male",
                                            "smoking": "never"})
        self.assertTrue(PersonLink.objects.filter(account=self.account).exists())

    def test_finished_setup_goes_to_the_dashboard(self):
        self.post()
        self.assertRedirects(self.client.get(reverse("setup")), reverse("my_dashboard"))

    def test_missing_consent_text_shows_a_holding_page(self):
        ConsentVersion.objects.all().delete()
        response = self.client.get(reverse("setup"))
        self.assertEqual(response.status_code, 503)


class TranslationTests(TestCase):
    def test_bengali_screens_are_in_bengali(self):
        self.client.cookies["django_language"] = "bn"
        response = self.client.get(reverse("signin"))
        self.assertContains(response, "সাইন ইন")
        self.assertNotContains(response, "No password needed")

    def test_bengali_invite_email(self):
        call_command("invite", "p@example.com", "--lang", "bn", stdout=StringIO())
        self.assertIn("আমন্ত্রণ", mail.outbox[0].subject)

    def test_every_screen_text_has_a_bengali_version(self):
        """Catches new English text that was added without a Bengali line."""
        from pathlib import Path
        try:
            import polib
        except ImportError:
            self.skipTest("pip install -r app/requirements-dev.txt")
        app = Path(__file__).resolve().parent.parent
        po = polib.pofile(str(app / "locale/bn/LC_MESSAGES/django.po"))
        done = {e.msgid for e in po.translated_entries()}
        found = set()
        for path in [*app.glob("identity/templates/**/*.html"),
                     *app.glob("payments/templates/**/*.html")]:
            found |= set(re.findall(r'{% translate "([^"]+)"', path.read_text()))
        for path in [app / "core/templates/core" / name for name in
                     ("base.html", "home.html", "faq.html", "disclaimer.html", "plans.html",
                      "calculators.html", "science.html", "billing.html", "results.html",
                      "marker_guide.html", "_ageline.html", "_rangebar.html", "_nadi_chat.html")]:
            found |= set(re.findall(r'{% translate "([^"]+)"', path.read_text()))
            found |= {re.sub(r"{{ (\w+) }}", r"%(\1)s", m) for m in
                      re.findall(r'{% blocktranslate[^%]*%}(.+?){% (?:endblocktranslate|plural) %}', path.read_text())}
        for path in [app / "identity/forms.py", app / "core/markers.py", app / "payments/views.py",
                     app / "core/chat.py", app / "core/views.py"]:
            found |= set(re.findall(r'_\("([^"]+)"\)', path.read_text()))
        self.assertEqual(found - done, set())


class MyDataTests(TestCase):
    """Screen 11. Withdrawal must delete every research row, and only this person's."""

    def setUp(self):
        from datetime import date as d
        from core.tests import BORN, form_data, make_participant
        self.form_data = form_data
        self.account = make_participant()
        self.other = make_participant("other@example.com")
        for who in (self.account, self.other):
            self.client.force_login(who)
            self.client.post(reverse("save_report"), form_data())
            self.client.post(reverse("save_report"), form_data(test_date="2026-11-10"))
        from research.models import BandMonth, DnaTest
        for who in (self.account, self.other):
            link = PersonLink.objects.get(account=who)
            BandMonth.objects.create(participant_id=link.participant_id, block=0, day_offset=0,
                                     device_model="Test band", steps=8000, steps_days=30)
            DnaTest.objects.create(participant_id=link.participant_id, day_offset=5,
                                   vendor="TruDiagnostic", clock="DunedinPACE", value=0.9)
        self.client.force_login(self.account)
        self.pid = PersonLink.objects.get(account=self.account).participant_id

    def research_rows(self, pid):
        from research.models import BandMonth, BloodMarker, BloodTest, DnaTest, Result
        return {
            "dna_test": DnaTest.objects.filter(participant_id=pid).count(),
            "participant": Participant.objects.filter(pk=pid).count(),
            "blood_test": BloodTest.objects.filter(participant_id=pid).count(),
            "blood_marker": BloodMarker.objects.filter(blood_test__participant_id=pid).count(),
            "result": Result.objects.filter(blood_test__participant_id=pid).count(),
            "band_month": BandMonth.objects.filter(participant_id=pid).count(),
        }

    def test_page_shows_counts(self):
        response = self.client.get(reverse("my_data"))
        self.assertContains(response, "2 blood tests")
        self.assertContains(response, "1 band month")
        self.assertContains(response, "1 DNA result")

    def test_page_shows_sex_and_smoking_in_words(self):
        response = self.client.get(reverse("my_data"))
        participant = Participant.objects.get(pk=self.pid)
        from .forms import SMOKING_CHOICES
        self.assertContains(response, str(dict(SMOKING_CHOICES)[participant.smoking]))

    def test_download_has_real_dates_and_values(self):
        response = self.client.get(reverse("download_my_data"))
        self.assertEqual(response["Content-Type"], "application/json; charset=utf-8")
        data = json.loads(response.content)
        self.assertEqual(data["email"], "p@example.com")
        self.assertEqual([t["date"] for t in data["blood_tests"]], ["2026-11-01", "2026-11-10"])
        self.assertEqual(data["blood_tests"][0]["markers"]["glucose"], {"value": 112, "unit": "mg/dL"})
        self.assertEqual(data["band_months"][0]["from"], "2026-11-01")
        self.assertEqual(data["dna_tests"][0]["date"], "2026-11-06")
        self.assertTrue(AuditLog.objects.filter(action="data_downloaded").exists())

    def test_withdraw_deletes_every_research_row(self):
        other_pid = PersonLink.objects.get(account=self.other).participant_id
        before_other = self.research_rows(other_pid)
        self.assertTrue(all(self.research_rows(self.pid).values()))

        self.assertContains(self.client.get(reverse("withdraw")), "cannot be undone")
        response = self.client.post(reverse("withdraw"))
        self.assertContains(response, "Your health data is deleted")

        self.assertEqual(set(self.research_rows(self.pid).values()), {0})
        self.assertFalse(PersonLink.objects.filter(account=self.account).exists())
        self.assertEqual(self.research_rows(other_pid), before_other)   # nobody else touched
        records = ConsentRecord.objects.filter(account=self.account)
        self.assertTrue(records.exists())
        self.assertFalse(records.filter(withdrawn_at__isnull=True).exists())
        self.assertTrue(AuditLog.objects.filter(action="withdrawn", actor=self.account).exists())
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_after_withdrawing_signing_in_asks_for_setup_again(self):
        self.client.post(reverse("withdraw"))
        self.client.force_login(self.account)
        self.assertRedirects(self.client.get(reverse("history")), reverse("setup"))

    def test_research_can_be_turned_off_and_on_without_losing_data(self):
        self.client.post(reverse("change_research"), {})
        self.assertFalse(ConsentRecord.in_research(self.account))
        self.assertTrue(PersonLink.objects.filter(account=self.account).exists())
        self.assertEqual(self.client.get(reverse("history")).status_code, 200)   # still has access
        self.client.post(reverse("change_research"), {"research": "on"})
        self.assertTrue(ConsentRecord.in_research(self.account))

    def test_delete_account_removes_the_email(self):
        Invite.create("p@example.com")
        self.client.post(reverse("delete_account"))
        self.account.refresh_from_db()
        self.assertFalse(self.account.is_active)
        self.assertEqual(self.account.email, "")
        self.assertIsNone(Account.objects.for_email("p@example.com"))
        self.assertFalse(Invite.objects.filter(email_hash=self.account.email_hash).exists())
        self.assertEqual(Invite.objects.count(), 0)
        self.assertEqual(set(self.research_rows(self.pid).values()), {0})
        with connection.cursor() as cursor:
            for table in ("identity_account", "identity_invite"):
                cursor.execute("SELECT * FROM %s" % table)
                self.assertNotIn("p@example.com", str(cursor.fetchall()))

    def test_recontact_can_be_turned_off_and_on(self):
        ConsentRecord.objects.create(account=self.account, purpose="recontact",
                                     consent_version=ConsentVersion.current("en"))
        self.client.post(reverse("change_recontact"), {})
        self.assertFalse(ConsentRecord.has_active(self.account, "recontact"))
        self.client.post(reverse("change_recontact"), {"recontact": "on"})
        self.assertTrue(ConsentRecord.has_active(self.account, "recontact"))
        self.assertTrue(ConsentRecord.has_access(self.account))   # terms untouched


class ReminderTests(TestCase):
    """The 12-month reminder is for pilot participants who asked to be contacted."""
    def setUp(self):
        from core.tests import form_data, make_participant
        self.account = make_participant(purposes=("pilot_research",))
        ConsentRecord.objects.create(account=self.account, purpose="recontact",
                                     consent_version=ConsentVersion.current("en"))
        self.client.force_login(self.account)
        self.client.post(reverse("save_report"), form_data(test_date="2025-12-01"))
        self.form_data = form_data

    def due(self, today):
        from datetime import date
        from identity.management.commands.send_reminders import due_for_reminder
        return due_for_reminder(date.fromisoformat(today))

    def test_due_30_days_before_the_repeat(self):
        self.assertEqual(self.due("2026-10-31"), [])
        self.assertEqual([a.pk for a, _d in self.due("2026-11-01")], [self.account.pk])

    def test_sent_once_and_logged(self):
        from unittest import mock
        with mock.patch("identity.management.commands.send_reminders.due_for_reminder",
                        return_value=self.due("2026-11-15")):
            call_command("send_reminders", stdout=StringIO())
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("12-month", mail.outbox[0].subject)
        self.assertIn("2026-12-01", mail.outbox[0].body)
        self.assertEqual(self.due("2026-11-16"), [])
        self.assertTrue(AuditLog.objects.filter(action="reminder_sent").exists())

    def test_not_sent_without_contact_consent(self):
        self.client.post(reverse("change_recontact"), {})
        self.assertEqual(self.due("2026-11-15"), [])

    def test_not_sent_after_the_repeat_is_done(self):
        self.client.post(reverse("save_report"), self.form_data(test_date="2026-11-10"))
        self.assertEqual(self.due("2026-11-15"), [])

    def test_not_sent_after_withdrawing(self):
        self.client.post(reverse("withdraw"))
        self.assertEqual(self.due("2026-11-15"), [])
