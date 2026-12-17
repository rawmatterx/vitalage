"""Tests for the web app. Run from the repo folder with:

    DJANGO_DEBUG=1 python app/manage.py test core
"""

from datetime import date
from pathlib import Path

from django.core.files.uploadedfile import SimpleUploadedFile

from django.test import TestCase
from django.urls import reverse

from core.views import EXAMPLE_REPORT, example_result
from identity.crypto import encrypt
from identity.models import Account, ConsentRecord, ConsentVersion, PersonLink
from research.models import BandMonth, BloodMarker, BloodTest, Participant, Result


def form_data(report=EXAMPLE_REPORT, test_date="2026-11-01", **extra):
    """The POST data the Add report form sends for a report."""
    data = {"test_date": test_date, "fasting": "yes"}
    for marker, (value, unit) in report.items():
        data["v_" + marker] = value
        data["u_" + marker] = unit
    data.update(extra)
    return data


# Born so that they are exactly 58.0 on the example test date, 2026-11-01.
BORN = date(1968, 11, 1)


def make_participant(email="p@example.com", born=BORN, sex="male", purposes=("terms", "research")):
    """An account that finished Setup: agreed to the terms (and by default to
    research use) and filled in About you. purposes=("pilot_research",) makes
    someone from the invite pilot instead."""
    account = Account.objects.create_user(email)
    for purpose in purposes:
        ConsentRecord.objects.create(account=account, purpose=purpose,
                                     consent_version=ConsentVersion.current("en"))
    link = PersonLink.objects.create(account=account, birth_date_encrypted=encrypt(born.isoformat()))
    Participant.objects.create(participant_id=link.participant_id, birth_year=born.year,
                               sex=sex, smoking="never")
    return account


class ParticipantTestCase(TestCase):
    """The report pages are for signed-in participants only."""
    def setUp(self):
        self.account = make_participant()
        self.client.force_login(self.account)


class HomePageTests(TestCase):
    def test_home_page_loads(self):
        response = self.client.get(reverse("home"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Start free")
        self.assertContains(response, reverse("signin"))
        self.assertNotContains(response, "invite email")

    def test_signed_in_people_see_their_dashboard_link(self):
        self.client.force_login(make_participant())
        self.assertContains(self.client.get(reverse("home")), reverse("my_dashboard"))

    def test_home_page_shows_the_science_result(self):
        # The README example: age 58 gives internal age 61.8 (+3.8 years).
        result = example_result()
        self.assertEqual(result["internal_age"], 61.8)
        self.assertEqual(result["gap"], 3.8)
        response = self.client.get(reverse("home"))
        self.assertContains(response, "61.8")
        self.assertContains(response, "+3.8 yrs")

    def test_health_check(self):
        response = self.client.get(reverse("health"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})


class AddReportTests(ParticipantTestCase):
    def test_form_shows_all_nine_markers(self):
        response = self.client.get(reverse("add_report"))
        self.assertEqual(response.status_code, 200)
        for marker in EXAMPLE_REPORT:
            self.assertContains(response, 'name="v_%s"' % marker)
        self.assertContains(response, "Never uploaded")

    def test_age_comes_from_the_birth_date(self):
        response = self.client.get(reverse("add_report"))
        self.assertNotContains(response, 'name="age"')
        response = self.client.post(reverse("review"), form_data())
        self.assertContains(response, "Your age on that day")
        self.assertContains(response, "58.0")

    def test_edit_values_puts_them_back_in_the_form(self):
        response = self.client.post(reverse("add_report"), form_data())
        self.assertContains(response, 'value="8400')


class ReviewTests(ParticipantTestCase):
    def test_shows_values_as_entered_with_flags(self):
        response = self.client.post(reverse("review"), form_data())
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Check your values")
        self.assertContains(response, '112<span class="unit">mg/dL</span>')     # glucose above the usual 70-100
        self.assertContains(response, '<span class="flag">high</span>', html=False)

    def test_wrong_unit_goes_back_to_the_form(self):
        # Albumin 4.1 g/L is impossible (it means 4.1 g/dL was meant).
        data = form_data(u_albumin="g/L")
        response = self.client.post(reverse("review"), data)
        self.assertContains(response, "Add a blood report")
        self.assertContains(response, "too high or too low for g/L")

    def test_too_many_missing_markers(self):
        report = {m: EXAMPLE_REPORT[m] for m in list(EXAMPLE_REPORT)[:5]}
        response = self.client.post(reverse("review"), form_data(report))
        self.assertContains(response, "at least 6 of the 9 markers")

    def test_test_date_is_required(self):
        response = self.client.post(reverse("review"), form_data(test_date=""))
        self.assertContains(response, "Enter the date of the blood test")

    def test_future_test_date_is_refused(self):
        response = self.client.post(reverse("review"), form_data(test_date="2999-01-01"))
        self.assertContains(response, "cannot be in the future")

    def test_non_fasting_warning(self):
        response = self.client.post(reverse("review"), form_data(fasting="no"))
        self.assertContains(response, "non-fasting")

    def test_get_is_not_allowed(self):
        self.assertEqual(self.client.get(reverse("review")).status_code, 405)


class SaveAndResultTests(ParticipantTestCase):
    def save(self, **kwargs):
        response = self.client.post(reverse("save_report"), form_data(**kwargs))
        return response, BloodTest.objects.order_by("-id").first()

    def test_full_report_matches_the_command_line(self):
        response, test = self.save()
        self.assertRedirects(response, reverse("result", args=[test.pk]))
        response = self.client.get(reverse("result", args=[test.pk]))
        self.assertContains(response, "61.8")        # internal age
        self.assertContains(response, "+3.8 yrs")    # gap
        self.assertContains(response, "1.18")        # pace estimate
        self.assertContains(response, "What moves your internal age")
        self.assertContains(response, "1 Nov 2026")

    def test_saves_markers_as_printed_and_converted(self):
        _response, test = self.save()
        self.assertTrue(test.complete)
        self.assertEqual(test.age, 58.0)
        glucose = test.markers.get(marker="glucose")
        self.assertEqual((glucose.value_as_printed, glucose.unit_as_printed), (112, "mg/dL"))
        self.assertAlmostEqual(glucose.value_canonical, 112 / 18.016, places=2)
        self.assertAlmostEqual(test.result.internal_age, 61.8, places=1)

    def test_first_test_is_day_zero_and_later_tests_count_days(self):
        _r, first = self.save()
        _r, second = self.save(test_date="2026-11-11")
        self.assertEqual((first.day_offset, second.day_offset), (0, 10))
        link = PersonLink.objects.get(account=self.account)
        self.assertEqual(link.anchor_date, date(2026, 11, 1))
        self.assertNotIn("2026", link.anchor_date_encrypted)

    def test_sending_twice_saves_once(self):
        self.save()
        self.save()
        self.assertEqual(BloodTest.objects.count(), 1)

    def test_missing_markers_give_a_range(self):
        report = dict(EXAMPLE_REPORT)
        del report["crp"]
        _r, test = self.save(report=report)
        self.assertFalse(test.complete)
        response = self.client.get(reverse("result", args=[test.pk]))
        self.assertContains(response, " to ")
        self.assertContains(response, "was not entered")
        self.assertContains(response, "CRP (hs-CRP)")
        self.assertNotContains(response, "What moves your internal age")

    def test_bad_values_are_checked_again(self):
        # Someone could skip the review page; saving must re-check.
        response = self.client.post(reverse("save_report"), form_data(u_albumin="g/L"))
        self.assertContains(response, "Add a blood report")
        self.assertFalse(BloodTest.objects.exists())

    def test_research_store_has_no_calendar_dates(self):
        from django.db import models
        for model in (Participant, BloodTest, BloodMarker, Result, BandMonth):
            for f in model._meta.get_fields():
                self.assertNotIsInstance(f, (models.DateField, models.DateTimeField),
                                         "%s.%s" % (model.__name__, f.name))

    def test_nobody_else_can_see_a_result(self):
        _r, test = self.save()
        self.client.force_login(make_participant("other@example.com"))
        self.assertEqual(self.client.get(reverse("result", args=[test.pk])).status_code, 404)
        self.client.post(reverse("delete_report", args=[test.pk]))
        self.assertTrue(BloodTest.objects.filter(pk=test.pk).exists())

    def test_delete_a_report(self):
        _r, test = self.save()
        self.client.post(reverse("delete_report", args=[test.pk]))
        self.assertFalse(BloodTest.objects.exists())
        self.assertFalse(BloodMarker.objects.exists())


class HistoryTests(ParticipantTestCase):
    def add(self, day):
        self.client.post(reverse("save_report"), form_data(test_date=day))

    def test_empty_history(self):
        response = self.client.get(reverse("history"))
        self.assertContains(response, "No blood reports saved yet")

    def test_pace_unlocks_after_three_tests_over_a_year(self):
        self.add("2025-01-10")
        self.add("2025-07-10")
        response = self.client.get(reverse("history"))
        self.assertContains(response, "Add 1 more full test")
        self.add("2026-02-10")
        response = self.client.get(reverse("history"))
        self.assertContains(response, "from 3 full tests over 1.1 years")
        self.assertContains(response, "10 Jan 2025")


SAMPLE_BAND = (Path(__file__).resolve().parents[2] / "examples" / "band_sample.csv")


class BandTests(ParticipantTestCase):
    def upload(self, content=None, device="Fitbit Charge 6"):
        content = content if content is not None else SAMPLE_BAND.read_bytes()
        return self.client.post(reverse("band"), {
            "file": SimpleUploadedFile("band.csv", content, content_type="text/csv"),
            "device_model": device})

    def test_needs_a_blood_test_first(self):
        self.assertContains(self.client.get(reverse("band")), "Add a blood report first")

    def test_upload_keeps_only_monthly_medians(self):
        self.client.post(reverse("save_report"), form_data(test_date="2026-10-15"))
        response = self.upload()
        self.assertContains(response, "Fitness Age")
        months = list(BandMonth.objects.all())
        self.assertTrue(months)
        # 35 days in the file; 2 are non-wear days (120 steps) and are dropped.
        self.assertEqual(sum(m.steps_days for m in months), 33)
        self.assertEqual(months[0].device_model, "Fitbit Charge 6")
        # Uploading the same file again replaces, not duplicates.
        self.upload()
        self.assertEqual(BandMonth.objects.count(), len(months))

    def test_vitalage_appears_when_band_covers_the_test(self):
        self.client.post(reverse("save_report"), form_data(test_date="2026-10-15"))
        self.upload()
        response = self.client.get(reverse("history"))
        self.assertNotContains(response, "needs band data")

    def test_bad_file(self):
        self.client.post(reverse("save_report"), form_data())
        response = self.upload(b"day,steps\nyesterday,100\n")
        self.assertContains(response, "Could not read this file")
        self.assertFalse(BandMonth.objects.exists())


class ReportPagesNeedSignInTests(TestCase):
    def test_signed_out_people_go_to_sign_in(self):
        for name in ("add_report", "review", "save_report", "history", "band"):
            response = self.client.post(reverse(name), form_data())
            self.assertRedirects(response, reverse("signin"))

    def test_without_setup_people_go_to_setup(self):
        self.client.force_login(Account.objects.create_user("new@example.com"))
        for name in ("add_report", "my_dashboard", "history", "band", "dna"):
            self.assertRedirects(self.client.get(reverse(name)), reverse("setup"))


class DnaAndChecklistTests(ParticipantTestCase):
    def dna(self, day="2026-11-05", clock="DunedinPACE", value=0.92):
        return self.client.post(reverse("dna"), {"test_date": day, "vendor": "TruDiagnostic",
                                                 "clock": clock, "value": value})

    def band(self, csv_text):
        return self.client.post(reverse("band"), {
            "file": SimpleUploadedFile("band.csv", csv_text.encode(), content_type="text/csv"),
            "device_model": "Test band"})

    def band_days(self, start, n):
        from datetime import timedelta
        lines = ["date,resting_hr,steps,sleep_hours,vo2max"]
        for i in range(n):
            lines.append("%s,62,8000,7.2," % (start + timedelta(days=i)).isoformat())
        return "\n".join(lines) + "\n"

    def test_needs_a_blood_test_first(self):
        self.assertContains(self.client.get(reverse("dna")), "Add a blood report first")

    def test_save_and_list(self):
        from research.models import DnaTest
        self.client.post(reverse("save_report"), form_data())
        response = self.dna()
        self.assertRedirects(response, reverse("dna"))
        test = DnaTest.objects.get()
        self.assertEqual((test.day_offset, test.clock, test.value), (4, "DunedinPACE", 0.92))
        self.assertContains(self.client.get(reverse("dna")), "5 Nov 2026")

    def test_implausible_values_are_refused(self):
        from research.models import DnaTest
        self.client.post(reverse("save_report"), form_data())
        self.assertContains(self.dna(value=58), "usually between 0.6 and 1.4")
        self.assertContains(self.dna(clock="GrimAge", value=0.9), "expected years")
        self.assertFalse(DnaTest.objects.exists())
        self.assertRedirects(self.dna(clock="GrimAge", value=61.2), reverse("dna"))

    def test_checklist_follows_the_protocol(self):
        """The pilot checklist now only feeds the admin overview, so check it directly."""
        from identity.models import PersonLink
        from .records import pilot_status
        link = lambda: PersonLink.objects.get(account=self.account)
        self.client.post(reverse("save_report"), form_data())          # 1 Nov 2026
        status = pilot_status(link())
        self.assertEqual(status["baseline"]["band_days"], 0)
        self.assertEqual(status["followup_due"], date(2027, 11, 1))
        self.band(self.band_days(date(2026, 10, 15), 35))
        self.dna(day="2026-12-20")                                      # 49 days later: too late
        status = pilot_status(link())
        self.assertTrue(status["baseline"]["band_ok"])
        self.assertIsNone(status["baseline"]["dna"])
        self.dna(day="2026-11-20")
        status = pilot_status(link())
        self.assertEqual(status["baseline"]["dna"].clock, "DunedinPACE")
        self.assertTrue(status["baseline"]["done"])

    def test_other_people_cannot_delete_a_result(self):
        from research.models import DnaTest
        self.client.post(reverse("save_report"), form_data())
        self.dna()
        pk = DnaTest.objects.get().pk
        self.client.force_login(make_participant("other@example.com"))
        self.assertEqual(self.client.post(reverse("delete_dna", args=[pk])).status_code, 404)
        self.assertTrue(DnaTest.objects.exists())


class PdfSummaryTests(ParticipantTestCase):
    def test_full_report(self):
        self.client.post(reverse("save_report"), form_data())
        test = BloodTest.objects.get()
        response = self.client.get(reverse("result_pdf", args=[test.pk]))
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertIn("vitalage-summary-2026-11-01.pdf", response["Content-Disposition"])
        self.assertTrue(response.content.startswith(b"%PDF"))

    def test_range_report(self):
        report = dict(EXAMPLE_REPORT)
        del report["crp"]
        self.client.post(reverse("save_report"), form_data(report=report))
        test = BloodTest.objects.get()
        self.assertTrue(self.client.get(reverse("result_pdf", args=[test.pk])).content.startswith(b"%PDF"))

    def test_nobody_else_can_download_it(self):
        self.client.post(reverse("save_report"), form_data())
        test = BloodTest.objects.get()
        self.client.force_login(make_participant("other@example.com"))
        self.assertEqual(self.client.get(reverse("result_pdf", args=[test.pk])).status_code, 404)


class DashboardTests(ParticipantTestCase):
    """The customer's home screen after Setup."""

    def test_empty_dashboard_asks_for_the_first_report(self):
        response = self.client.get(reverse("my_dashboard"))
        self.assertContains(response, "Add my first blood report")
        self.assertContains(response, 'aria-current="page"')     # the bottom tab bar

    def test_shows_latest_result_trend_and_next_step(self):
        self.client.post(reverse("save_report"), form_data(test_date="2026-05-14"))
        self.client.post(reverse("save_report"), form_data())        # 1 Nov 2026
        response = self.client.get(reverse("my_dashboard"))
        self.assertContains(response, "61.8")
        self.assertContains(response, "since last test")
        self.assertContains(response, "<polyline", count=2)
        self.assertContains(response, "unlock your pace of aging")
        self.assertContains(response, "15 May 2027")

    def test_signing_in_lands_on_the_dashboard(self):
        from identity.decorators import next_step
        self.assertEqual(next_step(self.account), "my_dashboard")


class MetricValueTests(TestCase):
    def test_steps_are_whole_numbers(self):
        from .templatetags.vitalage import metric_value
        self.assertEqual(metric_value(8266.5, "steps"), "8,266")
        self.assertEqual(metric_value(61.5, "resting_hr"), "61.5")


class InfoPageTests(TestCase):
    """FAQ, medical disclaimer and plans: open to anyone, linked from every page."""

    def test_pages_open_without_signing_in(self):
        for name, text in (("faq", "What is internal age?"), ("disclaimer", "not a medical device"),
                           ("plans", "Free while in beta")):
            self.assertContains(self.client.get(reverse(name)), text)

    def test_plans_take_no_payment(self):
        response = self.client.get(reverse("plans"))
        self.assertContains(response, "no payment is taken")
        self.assertContains(response, "disabled")

    def test_every_page_links_to_the_disclaimer(self):
        self.assertContains(self.client.get(reverse("signin")), reverse("disclaimer"))

    def test_bengali_faq(self):
        self.client.cookies["django_language"] = "bn"
        self.assertContains(self.client.get(reverse("faq")), "প্রশ্ন ও উত্তর")


class TrendChartTests(TestCase):
    def test_points_stay_inside_the_chart(self):
        from datetime import date
        from types import SimpleNamespace
        from . import charts
        rows = [{"date": date(2026, 1, 1), "age": 57.2, "result": SimpleNamespace(internal_age=62.6)},
                {"date": date(2026, 11, 1), "age": 58.0, "result": SimpleNamespace(internal_age=61.8)}]
        c = charts.trend(rows)
        for x, y in c["inner"]:
            self.assertTrue(0 <= x <= c["width"] and 0 <= y <= c["height"])
        self.assertIsNone(charts.trend([]))
        self.assertTrue(charts.trend(rows[:1])["single"])


class ViewSwitchTests(TestCase):
    """The Phone / Desktop switch in the top bar."""

    def test_choosing_a_view_sets_the_cookie_and_body_class(self):
        response = self.client.post(reverse("set_view"), {"view": "desktop", "next": "/faq/"})
        self.assertRedirects(response, "/faq/", fetch_redirect_response=False)
        self.assertEqual(response.cookies["va_view"].value, "desktop")
        self.assertContains(self.client.get(reverse("home")), "view-desktop")

    def test_pressing_the_chosen_view_again_goes_back_to_automatic(self):
        self.client.cookies["va_view"] = "phone"
        response = self.client.post(reverse("set_view"), {"view": "phone"})
        self.assertEqual(response.cookies["va_view"].value, "auto")

    def test_unknown_view_and_outside_next_are_ignored(self):
        response = self.client.post(reverse("set_view"),
                                    {"view": "tablet", "next": "https://example.com/"})
        self.assertEqual(response["Location"], "/")
        self.assertEqual(response.cookies["va_view"].value, "auto")


class ResultsAndGuideTests(ParticipantTestCase):
    """My results by body system, and the guide for each marker."""

    def test_results_without_reports_asks_for_one(self):
        response = self.client.get(reverse("results"))
        self.assertContains(response, "Add a blood report to see your markers here.")

    def test_results_groups_every_marker_by_system(self):
        self.client.post(reverse("save_report"), form_data())
        response = self.client.get(reverse("results"))
        for name in ("Inflammation and immunity", "Blood sugar", "Kidney", "Red blood cells"):
            self.assertContains(response, name)
        self.assertContains(response, reverse("marker_guide", args=["crp"]))

    def test_marker_guide_shows_the_persons_value(self):
        self.client.post(reverse("save_report"), form_data())
        response = self.client.get(reverse("marker_guide", args=["crp"]))
        self.assertContains(response, "C-reactive protein (CRP)")
        self.assertContains(response, "What tends to help")
        self.assertContains(response, "Lowers your age")

    def test_unknown_marker_is_not_found(self):
        self.assertEqual(self.client.get(reverse("marker_guide", args=["sodium"])).status_code, 404)

    def test_pages_need_sign_in(self):
        self.client.logout()
        for url in (reverse("results"), reverse("billing"), reverse("marker_guide", args=["crp"])):
            self.assertEqual(self.client.get(url).status_code, 302)


class BillingTests(ParticipantTestCase):
    def test_billing_shows_free_beta_and_plus_price(self):
        response = self.client.get(reverse("billing"))
        self.assertContains(response, "Free beta")
        self.assertContains(response, "₹199 a month")
        self.assertContains(response, "₹499 a month")
        self.assertContains(response, "Up to 6")


class MarkerMathTests(TestCase):
    def test_younger_side_follows_the_weight_sign(self):
        from core.markers import younger_side
        from phenoage.explain import REFERENCE_PROFILE
        from phenoage.partial import NORMAL_RANGES
        self.assertEqual(younger_side("albumin"), (REFERENCE_PROFILE["albumin"], NORMAL_RANGES["albumin"][1]))
        self.assertEqual(younger_side("crp"), (NORMAL_RANGES["crp"][0], REFERENCE_PROFILE["crp"]))

    def test_value_outside_the_lab_range_is_marked(self):
        from core.markers import marker_row
        self.assertEqual(marker_row("glucose", 140, "mg/dL")["tone"], "out")


class PlansPriceTests(TestCase):
    def test_plans_page_shows_plus_at_199_a_month(self):
        response = self.client.get(reverse("plans"))
        self.assertContains(response, "₹199 a month", count=2)
        self.assertContains(response, "₹499 a month", count=2)
        self.assertContains(response, "Up to 6 people in one family")
