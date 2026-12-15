"""Health calculators: published formulas that turn lab values into an
easier number to understand. Each function returns the number and a band
("good", "watch" or "high") that the Calculators page puts into words.

They are for learning only. None of them diagnoses anything on its own:
most need a repeat test or a doctor's look before they mean anything.

Sources (also listed on the page):
  eGFR        Inker LA et al. N Engl J Med 2021;385:1737-49 (CKD-EPI 2021, no race term)
  Glucose     American Diabetes Association, Standards of Care in Diabetes 2025
  hs-CRP      Pearson TA et al. Circulation 2003;107:499-511 (AHA/CDC statement)
  Lymphocytes Usual adult range on most Indian lab reports, about 1.0 to 4.8 x10^3/uL
  BMI         WHO Expert Consultation. Lancet 2004;363:157-63 (Asian cut-offs)
  Waist       Browning LM, Hsieh SD, Ashwell M. Nutr Res Rev 2010;23:247-69; NICE NG246 (2025)
  Non-HDL     NCEP ATP III, Circulation 2002;106:3143
  TG/HDL      McLaughlin T et al. Ann Intern Med 2003;139:802-9
  HOMA-IR     Matthews DR et al. Diabetologia 1985;28:412-9
  FIB-4       Sterling RK et al. Hepatology 2006;43:1317-25; McPherson S et al.
              Am J Gastroenterol 2017;112:740-51 (age 65 and over)
"""

import math
from dataclasses import dataclass

GOOD, WATCH, HIGH = "good", "watch", "high"


@dataclass
class Answer:
    value: float
    band: str          # GOOD, WATCH or HIGH
    stage: str = ""    # a short code the page turns into words, e.g. "G2"


def egfr(creatinine_mg_dl, age, sex):
    """Kidney filtering rate (mL/min/1.73 m2), CKD-EPI 2021 creatinine equation."""
    female = sex == "female"
    kappa = 0.7 if female else 0.9
    alpha = -0.241 if female else -0.302
    ratio = creatinine_mg_dl / kappa
    value = 142 * min(ratio, 1) ** alpha * max(ratio, 1) ** -1.200 * 0.9938 ** age
    if female:
        value *= 1.012
    for limit, stage in ((90, "G1"), (60, "G2"), (45, "G3a"), (30, "G3b"), (15, "G4")):
        if value >= limit:
            break
    else:
        stage = "G5"
    band = GOOD if value >= 90 else WATCH if value >= 60 else HIGH
    return Answer(value, band, stage)


def glucose_band(glucose_mg_dl):
    """Fasting glucose bands (ADA): below 100, 100 to 125, 126 or more."""
    band = GOOD if glucose_mg_dl < 100 else WATCH if glucose_mg_dl < 126 else HIGH
    return Answer(glucose_mg_dl, band)


def crp_band(crp_mg_l):
    """hs-CRP heart-risk bands (AHA/CDC): below 1, 1 to 3, above 3.
    Above 10 usually means a recent infection or injury, not long-term risk."""
    band = GOOD if crp_mg_l < 1 else WATCH if crp_mg_l <= 3 else HIGH
    return Answer(crp_mg_l, band, "acute" if crp_mg_l > 10 else "")


def lymphocyte_count(wbc_thousands, lymphocyte_pct):
    """Absolute lymphocyte count in x10^3/uL (thousands per cumm)."""
    value = wbc_thousands * lymphocyte_pct / 100
    band = GOOD if 1.0 <= value <= 4.8 else WATCH
    return Answer(value, band, "low" if value < 1.0 else "high" if value > 4.8 else "")


def bmi(weight_kg, height_cm):
    """Body mass index with the WHO cut-offs for Asian adults."""
    value = weight_kg / (height_cm / 100) ** 2
    if value < 18.5:
        return Answer(value, WATCH, "under")
    if value < 23:
        return Answer(value, GOOD, "healthy")
    if value < 27.5:
        return Answer(value, WATCH, "raised")
    return Answer(value, HIGH, "high")


def waist_to_height(waist_cm, height_cm):
    """Waist divided by height. Keeping it below 0.5 is the usual advice."""
    value = waist_cm / height_cm
    band = GOOD if value < 0.5 else WATCH if value < 0.6 else HIGH
    return Answer(value, band)


def non_hdl(total_mg_dl, hdl_mg_dl):
    """Total cholesterol minus HDL: all the cholesterol that can clog arteries."""
    value = total_mg_dl - hdl_mg_dl
    band = GOOD if value < 130 else WATCH if value < 160 else HIGH
    return Answer(value, band)


def tg_hdl(triglycerides_mg_dl, hdl_mg_dl):
    """Triglycerides divided by HDL (both mg/dL). 3.5 or more often goes with insulin resistance."""
    value = triglycerides_mg_dl / hdl_mg_dl
    band = GOOD if value < 2 else WATCH if value < 3.5 else HIGH
    return Answer(value, band)


def homa_ir(insulin_uiu_ml, glucose_mg_dl):
    """Insulin resistance estimate from fasting insulin and fasting glucose."""
    value = insulin_uiu_ml * glucose_mg_dl / 405
    band = GOOD if value < 2 else WATCH if value < 2.5 else HIGH
    return Answer(value, band)


def fib4(age, ast, alt, platelets_thousands):
    """Liver scarring score. Low cut-off is 2.0 from age 65 (McPherson 2017)."""
    value = age * ast / (platelets_thousands * math.sqrt(alt))
    low = 2.0 if age >= 65 else 1.30
    band = GOOD if value < low else WATCH if value <= 2.67 else HIGH
    return Answer(value, band, "young" if age < 35 else "")


def platelets_in_thousands(value):
    """Indian reports print platelets three ways. Turn any of them into x10^3/uL:
    2.5 (lakhs/cumm) -> 250, 250 (x10^3/uL) -> 250, 250000 (/cumm) -> 250."""
    if value < 10:
        return value * 100
    if value > 2000:
        return value / 1000
    return value


def wbc_in_thousands(value):
    """8400 (cells/cumm) -> 8.4; 8.4 (x10^3/uL) stays 8.4."""
    return value / 1000 if value > 200 else value
