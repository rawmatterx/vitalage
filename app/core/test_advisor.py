"""Tests for the AI report guide (core/advisor.py). No real AI is called:
the "stub" provider gives a fixed reply, and Gemini calls are faked.

    DJANGO_DEBUG=1 python app/manage.py test core
"""

import json
from unittest import mock

from django.test import TestCase
from django.urls import reverse

from core import advisor
from core.tests import BORN, form_data, make_participant
from identity.models import AuditLog, ConsentRecord
from research.models import AdvisorNote, BloodTest

STUB = {"ADVISOR_PROVIDER": "stub"}


def gemini_reply(note=None, thought=True):
    """What the Gemini API sends back, as bytes."""
    note = note or {"headline": "Mostly good news.", "summary": "Your values look steady.",
                    "markers": [{"marker": "CRP", "explanation": "A sign of inflammation."}],
                    "going_well": ["Albumin is healthy."], "to_watch": ["Glucose is a bit high."],
                    "everyday_steps": ["Walk 30 minutes a day."],
                    "ask_your_doctor": ["Should I check HbA1c?"]}
    parts = ([{"text": "thinking...", "thought": True}] if thought else []) + [{"text": json.dumps(note)}]
    return json.dumps({"candidates": [{"content": {"parts": parts}}],
                       "usageMetadata": {"promptTokenCount": 900, "candidatesTokenCount": 400,
                                         "thoughtsTokenCount": 300}}).encode()


class FakeResponse:
    def __init__(self, body):
        self.body = body

    def read(self):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class GuideTestCase(TestCase):
    def setUp(self):
        self.account = make_participant()
        self.client.force_login(self.account)

    def save_report(self):
        self.client.post(reverse("save_report"), form_data())
        return BloodTest.objects.get()

    def turn_on(self, report=None):
        data = {"agree": "on"}
        if report:
            data["report"] = report.pk
        return self.client.post(reverse("advisor_consent"), data)


class GuideOffTests(GuideTestCase):
    """With no ADVISOR_PROVIDER set the guide does not exist."""

    @mock.patch.dict("os.environ", {"ADVISOR_PROVIDER": ""})
    def test_off_by_default(self):
        test = self.save_report()
        response = self.client.get(reverse("result", args=[test.pk]))
        self.assertNotContains(response, "AI report guide")
        self.assertEqual(self.client.post(reverse("advisor_explain", args=[test.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("advisor_consent")).status_code, 404)
        self.assertNotContains(self.client.get(reverse("my_data")), "AI report guide")


@mock.patch.dict("os.environ", STUB)
class ConsentTests(GuideTestCase):
    def test_result_offers_to_turn_it_on_and_sends_nothing(self):
        test = self.save_report()
        with mock.patch("core.advisor.ask_model") as ask:
            response = self.client.get(reverse("result", args=[test.pk]))
            self.assertContains(response, "Turn on Nadi")
            # Asking for an explanation without consent goes to the consent screen.
            response = self.client.post(reverse("advisor_explain", args=[test.pk]))
            self.assertRedirects(response, reverse("advisor_consent") + "?report=%d" % test.pk)
            ask.assert_not_called()
        self.assertFalse(AdvisorNote.objects.exists())

    def test_consent_needs_the_box_ticked(self):
        test = self.save_report()
        response = self.client.post(reverse("advisor_consent"), {"report": test.pk})
        self.assertContains(response, "Tick the box")
        self.assertFalse(ConsentRecord.has_active(self.account, "ai_advisor"))

    def test_turning_on_records_consent_and_explains_the_report(self):
        test = self.save_report()
        response = self.turn_on(test)
        self.assertRedirects(response, reverse("result", args=[test.pk]))
        self.assertTrue(ConsentRecord.has_active(self.account, "ai_advisor"))
        self.assertTrue(AuditLog.objects.filter(action="consent_granted", target="ai_advisor ai-1").exists())
        response = self.client.get(reverse("result", args=[test.pk]))
        self.assertContains(response, "Test reply")
        self.assertContains(response, "not a diagnosis")
        self.assertContains(response, "test mode")

    def test_research_consent_is_separate(self):
        self.turn_on()
        self.assertTrue(ConsentRecord.in_research(self.account))
        ConsentRecord.objects.filter(purpose="research").delete()
        self.assertTrue(ConsentRecord.has_active(self.account, "ai_advisor"))
        self.assertFalse(ConsentRecord.in_research(self.account))

    def test_new_reports_are_explained_automatically_once_on(self):
        self.turn_on()
        test = self.save_report()
        self.assertTrue(AdvisorNote.objects.filter(blood_test=test).exists())

    def test_turning_off_deletes_explanations(self):
        test = self.save_report()
        self.turn_on(test)
        self.assertContains(self.client.get(reverse("my_data")), "AI report guide")
        response = self.client.post(reverse("advisor_settings"), {})
        self.assertRedirects(response, reverse("my_data"))
        self.assertFalse(ConsentRecord.has_active(self.account, "ai_advisor"))
        self.assertFalse(AdvisorNote.objects.exists())
        # The report itself stays.
        self.assertTrue(BloodTest.objects.filter(pk=test.pk).exists())

    def test_switch_on_from_account_page_goes_to_consent(self):
        response = self.client.post(reverse("advisor_settings"), {"advisor": "on"})
        self.assertRedirects(response, reverse("advisor_consent"))

    def test_someone_elses_report_is_not_found(self):
        test = self.save_report()
        other = make_participant(email="other@example.com")
        self.client.force_login(other)
        self.turn_on()
        self.assertEqual(self.client.post(reverse("advisor_explain", args=[test.pk])).status_code, 404)

    def test_download_includes_explanations(self):
        test = self.save_report()
        self.turn_on(test)
        data = json.loads(self.client.get(reverse("download_my_data")).content)
        self.assertIn("ai_guide_explanation", data["blood_tests"][0])


@mock.patch.dict("os.environ", STUB)
class ExplainTests(GuideTestCase):
    def setUp(self):
        super().setUp()
        self.test = self.save_report()
        advisor.grant(self.account)

    def test_made_once_then_kept(self):
        with mock.patch("core.advisor.ask_model", wraps=advisor.ask_model) as ask:
            self.client.post(reverse("advisor_explain", args=[self.test.pk]))
            self.client.post(reverse("advisor_explain", args=[self.test.pk]))
            self.assertEqual(ask.call_count, 1)
        self.assertEqual(AdvisorNote.objects.count(), 1)

    def test_payload_holds_no_identity_or_dates(self):
        payload = json.dumps(advisor.build_payload(self.test, self.test.participant))
        for secret in ("p@example.com", BORN.isoformat(), "1968", "2026-11-01"):
            self.assertNotIn(secret, payload)
        data = json.loads(payload)
        self.assertEqual(data["age_years"], 58.0)
        self.assertEqual(len(data["markers"]), 9)
        glucose = next(m for m in data["markers"] if m["marker"].startswith("Glucose"))
        self.assertEqual(glucose["status"], "above usual range")
        self.assertIn("internal_age", data["vitalage_result"])

    def test_normal_report_has_no_doctor_alert(self):
        self.client.post(reverse("advisor_explain", args=[self.test.pk]))
        note = AdvisorNote.objects.get().body
        self.assertFalse(note["see_doctor_soon"])
        self.assertNotContains(self.client.get(reverse("result", args=[self.test.pk])),
                               "Please see a doctor soon")

    def test_doctor_alert_comes_from_fixed_limits_not_the_model(self):
        high = form_data(test_date="2026-11-10", v_glucose=320, v_wbc=23000)
        self.client.post(reverse("save_report"), high)
        test = BloodTest.objects.order_by("-pk").first()
        # The model asks for no alert; the limits still give one.
        reply = {"headline": "Hi", "see_doctor_soon": False}
        with mock.patch("core.advisor.ask_model", return_value=(json.dumps(reply), (1, 1))):
            self.client.post(reverse("advisor_explain", args=[test.pk]))
        note = AdvisorNote.objects.get(blood_test=test).body
        self.assertTrue(note["see_doctor_soon"])
        self.assertIn("Glucose (fasting), WBC (total count)", note["see_doctor_reason"])
        self.assertContains(self.client.get(reverse("result", args=[test.pk])), "Please see a doctor soon")

    def test_model_cannot_raise_an_alert(self):
        reply = {"headline": "Hi", "see_doctor_soon": True, "see_doctor_reason": "Panic"}
        with mock.patch("core.advisor.ask_model", return_value=(json.dumps(reply), (1, 1))):
            self.client.post(reverse("advisor_explain", args=[self.test.pk]))
        note = AdvisorNote.objects.get().body
        self.assertFalse(note["see_doctor_soon"])
        self.assertEqual(note["see_doctor_reason"], "")

    def test_doctor_alert_in_bengali(self):
        self.account.language = "bn"
        self.account.save()
        self.assertIn("স্বাভাবিক সীমার অনেক বাইরে",
                      advisor.doctor_check({"glucose": (40, "mg/dL")}, "bn")[1])

    def test_doctor_limits_cover_every_marker_and_use_both_units(self):
        from phenoage.core import MARKERS
        self.assertEqual(set(advisor.SEE_DOCTOR_LIMITS), set(MARKERS))
        self.assertEqual(advisor.far_outside({"glucose": (13.0, "mmol/L")}), [])
        self.assertEqual(advisor.far_outside({"glucose": (260, "mg/dL")}), ["Glucose (fasting)"])
        self.assertEqual(advisor.far_outside({"creatinine": (2.4, "mg/dL")}), ["Creatinine"])
        self.assertEqual(advisor.far_outside({"crp": (60, "mg/L")}), ["CRP (hs-CRP)"])

    def test_monthly_limit(self):
        with mock.patch.dict("os.environ", {"ADVISOR_MONTHLY_LIMIT": "0"}):
            response = self.client.post(reverse("advisor_explain", args=[self.test.pk]), follow=True)
        self.assertContains(response, "this month&#x27;s explanations")
        self.assertFalse(AdvisorNote.objects.exists())

    def test_monthly_limit_counts_everyone(self):
        self.client.post(reverse("advisor_explain", args=[self.test.pk]))
        self.assertEqual(advisor.used_this_month(), 1)
        other = make_participant("other@example.com")
        self.client.force_login(other)
        self.client.post(reverse("save_report"), form_data())
        advisor.grant(other)
        test = BloodTest.objects.order_by("-pk").first()
        with mock.patch.dict("os.environ", {"ADVISOR_MONTHLY_LIMIT": "1"}):
            response = self.client.post(reverse("advisor_explain", args=[test.pk]), follow=True)
        self.assertContains(response, "this month&#x27;s explanations")
        self.assertEqual(AdvisorNote.objects.count(), 1)

    def test_daily_limit(self):
        with mock.patch.dict("os.environ", {"ADVISOR_DAILY_LIMIT": "0"}):
            response = self.client.post(reverse("advisor_explain", args=[self.test.pk]), follow=True)
        self.assertContains(response, "today&#x27;s limit")
        self.assertFalse(AdvisorNote.objects.exists())

    def test_a_failure_keeps_the_report_and_says_so(self):
        with mock.patch("core.advisor.ask_model", side_effect=advisor.AdvisorError("The guide is not available right now. Please try again later.")):
            response = self.client.post(reverse("advisor_explain", args=[self.test.pk]), follow=True)
        self.assertContains(response, "not available right now")
        self.assertContains(response, "Explain my report")

    def test_saving_still_works_when_the_guide_fails(self):
        with mock.patch("core.advisor.ask_model", side_effect=advisor.AdvisorError("down")):
            response = self.client.post(reverse("save_report"), form_data(test_date="2026-12-01"))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(BloodTest.objects.count(), 2)


class ParseReplyTests(TestCase):
    def test_keeps_known_fields_only(self):
        note = advisor.parse_reply(json.dumps({"headline": "Hi", "summary": "S", "markers": [],
                                               "going_well": ["a", 3, ""], "evil": "x",
                                               "see_doctor_soon": "yes"}))
        self.assertEqual(note["going_well"], ["a"])
        self.assertNotIn("evil", note)
        self.assertFalse(note["see_doctor_soon"])   # the model never decides this

    def test_bad_json_is_an_error(self):
        with self.assertRaises(advisor.AdvisorError):
            advisor.parse_reply("not json")
        with self.assertRaises(advisor.AdvisorError):
            advisor.parse_reply(json.dumps({"summary": "no headline"}))

    def test_code_fences_are_removed(self):
        self.assertEqual(advisor.parse_reply('```json\n{"headline": "Hi"}\n```')["headline"], "Hi")


class GeminiTests(TestCase):
    def call(self, env):
        with mock.patch.dict("os.environ", env), \
             mock.patch("urllib.request.urlopen", return_value=FakeResponse(gemini_reply())) as urlopen:
            text, tokens = advisor.ask_model("system", '{"age_years": 58}')
        return urlopen.call_args[0][0], text, tokens

    def test_gemini_api_key(self):
        request, text, tokens = self.call({"ADVISOR_PROVIDER": "gemini", "GEMINI_API_KEY": "k",
                                           "GEMINI_MODEL": ""})
        self.assertEqual(request.full_url, "https://generativelanguage.googleapis.com/v1beta/models/"
                                           "gemini-3.8-flash:generateContent")
        self.assertEqual(request.get_header("X-goog-api-key"), "k")
        body = json.loads(request.data)
        self.assertEqual(body["generationConfig"]["responseMimeType"], "application/json")
        self.assertEqual(body["generationConfig"]["thinkingConfig"], {"thinkingLevel": "low"})
        self.assertEqual(advisor.parse_reply(text)["headline"], "Mostly good news.")
        self.assertNotIn("thinking...", text)
        self.assertEqual(tokens, (900, 700))

    def test_vertex_default_model(self):
        request, _, _ = self.call({"ADVISOR_PROVIDER": "vertex", "GEMINI_API_KEY": "k",
                                   "GOOGLE_CLOUD_LOCATION": "", "GEMINI_MODEL": ""})
        self.assertEqual(request.full_url, "https://aiplatform.googleapis.com/v1/publishers/google/"
                                           "models/gemini-3.8-flash:generateContent")
        body = json.loads(request.data)
        self.assertNotIn("see_doctor_soon", body["generationConfig"]["responseSchema"]["properties"])
        self.assertNotIn("see_doctor_soon", body["systemInstruction"]["parts"][0]["text"])

    def test_vertex(self):
        request, _, _ = self.call({"ADVISOR_PROVIDER": "vertex", "GEMINI_API_KEY": "k",
                                   "GOOGLE_CLOUD_LOCATION": "", "GEMINI_MODEL": "gemini-3.1-flash-lite"})
        self.assertEqual(request.full_url, "https://aiplatform.googleapis.com/v1/publishers/google/"
                                           "models/gemini-3.1-flash-lite:generateContent")
        self.assertEqual(request.get_header("X-goog-api-key"), "k")

    def test_no_key_is_a_friendly_error(self):
        with mock.patch.dict("os.environ", {"ADVISOR_PROVIDER": "gemini", "GEMINI_API_KEY": ""}):
            with self.assertRaises(advisor.AdvisorError):
                advisor.ask_model("system", "{}")

    def test_http_error_is_a_friendly_error(self):
        import urllib.error
        error = urllib.error.HTTPError("u", 429, "Too many", {}, None)
        with mock.patch.dict("os.environ", {"ADVISOR_PROVIDER": "gemini", "GEMINI_API_KEY": "k"}), \
             mock.patch("urllib.request.urlopen", side_effect=error):
            with self.assertRaises(advisor.AdvisorError):
                advisor.ask_model("system", "{}")

    def test_local_medgemma(self):
        reply = json.dumps({"choices": [{"message": {"content": '{"headline": "Hi"}'}}]}).encode()
        with mock.patch.dict("os.environ", {"ADVISOR_PROVIDER": "local",
                                            "ADVISOR_LOCAL_URL": "http://localhost:11434/"}), \
             mock.patch("urllib.request.urlopen", return_value=FakeResponse(reply)) as urlopen:
            text, _ = advisor.ask_model("system", "{}")
        self.assertEqual(urlopen.call_args[0][0].full_url, "http://localhost:11434/v1/chat/completions")
        self.assertEqual(json.loads(urlopen.call_args[0][0].data)["model"], "medgemma")
        self.assertEqual(advisor.parse_reply(text)["headline"], "Hi")
