"""Tests for the health calculators and their page. Run with:

    DJANGO_DEBUG=1 python app/manage.py test core
"""

from django.test import TestCase
from django.urls import reverse

from core import calculators as calc
from core.calculator_page import run
from core.tests import ParticipantTestCase, form_data


class FormulaTests(TestCase):
    """Worked examples checked by hand against the published formulas."""

    def test_egfr_ckd_epi_2021(self):
        # Man, 50, creatinine 1.0 mg/dL -> 142 x (1.0/0.9)^-1.2 x 0.9938^50 = 91.7.
        self.assertAlmostEqual(calc.egfr(1.0, 50, "male").value, 91.7, delta=0.5)
        # Woman, 50, creatinine 0.7 -> 142 x 0.9938^50 x 1.012 = 105.3.
        self.assertAlmostEqual(calc.egfr(0.7, 50, "female").value, 105.3, delta=0.5)
        self.assertEqual(calc.egfr(1.0, 50, "male").stage, "G1")
        self.assertEqual(calc.egfr(1.4, 70, "male").stage, "G3a")
        self.assertEqual(calc.egfr(6.0, 60, "male").stage, "G5")

    def test_glucose_and_crp_bands(self):
        self.assertEqual(calc.glucose_band(92).band, calc.GOOD)
        self.assertEqual(calc.glucose_band(110).band, calc.WATCH)
        self.assertEqual(calc.glucose_band(126).band, calc.HIGH)
        self.assertEqual(calc.crp_band(0.8).band, calc.GOOD)
        self.assertEqual(calc.crp_band(3.0).band, calc.WATCH)
        self.assertEqual(calc.crp_band(12).stage, "acute")

    def test_lymphocytes_from_cells_per_cumm(self):
        answer = calc.lymphocyte_count(calc.wbc_in_thousands(8400), 24)
        self.assertAlmostEqual(answer.value, 2.016)
        self.assertEqual(answer.band, calc.GOOD)
        self.assertEqual(calc.lymphocyte_count(4.0, 20).stage, "low")

    def test_bmi_uses_asian_cut_offs(self):
        self.assertAlmostEqual(calc.bmi(70, 170).value, 24.2, delta=0.05)
        self.assertEqual(calc.bmi(70, 170).stage, "raised")   # would be "normal" on the 25 cut-off
        self.assertEqual(calc.bmi(60, 170).stage, "healthy")
        self.assertEqual(calc.bmi(85, 170).stage, "high")

    def test_ratios(self):
        self.assertEqual(calc.non_hdl(200, 45).value, 155)
        self.assertAlmostEqual(calc.tg_hdl(180, 40).value, 4.5)
        self.assertEqual(calc.tg_hdl(180, 40).band, calc.HIGH)
        self.assertAlmostEqual(calc.waist_to_height(85, 170).value, 0.5)
        self.assertEqual(calc.waist_to_height(85, 170).band, calc.WATCH)

    def test_homa_ir(self):
        self.assertAlmostEqual(calc.homa_ir(10, 90).value, 2.22, delta=0.01)

    def test_fib4_and_platelet_units(self):
        for printed in (2.5, 250, 250000):
            self.assertEqual(calc.platelets_in_thousands(printed), 250)
        # Age 50, AST 30, ALT 36, platelets 250 -> 50*30 / (250*6) = 1.0
        self.assertAlmostEqual(calc.fib4(50, 30, 36, 250).value, 1.0)
        self.assertEqual(calc.fib4(50, 30, 36, 250).band, calc.GOOD)
        # 1.5 is "in between" under 65 but low from 65 on.
        self.assertEqual(calc.fib4(60, 30, 36, 200).band, calc.WATCH)
        self.assertEqual(calc.fib4(66, 30, 36, 220).band, calc.GOOD)

    def test_run_skips_calculators_without_their_values(self):
        out = run({"glucose": 95, "creatinine": 1.0, "age": None, "sex": ""})
        self.assertEqual(set(out), {"glucose"})


class PageTests(TestCase):
    def test_open_to_anyone(self):
        response = self.client.get(reverse("calculators"))
        self.assertContains(response, "Health calculators")
        self.assertContains(response, "Nothing you type on this page is saved.")

    def test_typed_values_give_answers(self):
        response = self.client.post(reverse("calculators"), {
            "age": 50, "sex": "male", "creatinine": 1.0, "weight": 70, "height": 170,
            "ast": 30, "alt": 36, "platelets": 2.5})
        self.assertContains(response, "mL/min/1.73 m²")
        self.assertContains(response, "23 to 27.4: raised risk for Asian adults.")
        self.assertContains(response, "Low chance of liver scarring.")

    def test_bad_value_is_flagged(self):
        response = self.client.post(reverse("calculators"), {"glucose": -5})
        self.assertContains(response, "Some values look wrong.")

    def test_bengali(self):
        self.client.cookies["django_language"] = "bn"
        self.assertContains(self.client.get(reverse("calculators")), "স্বাস্থ্য ক্যালকুলেটর")


class FilledFromReportTests(ParticipantTestCase):
    def test_boxes_start_with_the_latest_report(self):
        self.client.post(reverse("save_report"), form_data())
        response = self.client.get(reverse("calculators"))
        self.assertContains(response, "We filled the boxes from your blood report of 1 Nov 2026")
        # Example report: creatinine 1.0 mg/dL, glucose 112 mg/dL, CRP 3.5 mg/L.
        self.assertContains(response, 'name="creatinine" value="1.0"')
        self.assertContains(response, 'name="glucose" value="112.0"')
        self.assertContains(response, "100 to 125: the range doctors call prediabetes, when fasting.")
        self.assertContains(response, "Above 3: the higher heart-risk group.")

    def test_nothing_is_saved(self):
        from research.models import BloodTest
        before = BloodTest.objects.count()
        self.client.post(reverse("calculators"), {"glucose": 130})
        self.assertEqual(BloodTest.objects.count(), before)

    def test_dashboard_links_here(self):
        self.client.post(reverse("save_report"), form_data())
        self.assertContains(self.client.get(reverse("my_dashboard")), reverse("calculators"))


class SciencePageTests(TestCase):
    def test_open_to_anyone_and_linked(self):
        response = self.client.get(reverse("science"))
        self.assertContains(response, "The science behind VitalAge")
        self.assertContains(response, "GrimAge2")
        self.assertContains(response, reverse("calculators"))
        self.assertContains(self.client.get(reverse("home")), reverse("science"))
        self.assertContains(self.client.get(reverse("calculators")), reverse("science"))

    def test_bengali(self):
        self.client.cookies["django_language"] = "bn"
        self.assertContains(self.client.get(reverse("science")), "VitalAge-এর পেছনের বিজ্ঞান")
