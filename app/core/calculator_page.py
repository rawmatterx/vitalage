"""The Calculators page: the form, filling it from the person's latest saved
report, and running every calculator that has the values it needs.

Nothing typed here is saved. Values only live in the page and the reply.
"""

from datetime import date

from django import forms
from django.utils.translation import gettext_lazy as _

from phenoage.history import age_on
from phenoage.units import to_canonical
from research.models import Participant

from . import calculators as calc


def _num(low, high):
    return forms.FloatField(required=False, min_value=low, max_value=high,
                            widget=forms.NumberInput(attrs={"step": "any", "inputmode": "decimal"}))


class CalculatorForm(forms.Form):
    """Every box is optional. Labels and units are written in the template."""
    age = _num(18, 110)
    sex = forms.ChoiceField(required=False, choices=[("", "-"), ("male", _("Male")), ("female", _("Female"))])
    # From the VitalAge blood report
    creatinine = _num(0.1, 20)        # mg/dL
    glucose = _num(20, 600)           # mg/dL
    crp = _num(0.01, 300)             # mg/L
    wbc = _num(0.5, 50000)            # cells/cumm or x10^3/uL
    lymphocyte_pct = _num(1, 90)      # %
    # Extra values, typed in
    weight = _num(20, 300)            # kg
    height = _num(100, 230)           # cm
    waist = _num(40, 200)             # cm
    total_chol = _num(50, 600)        # mg/dL
    hdl = _num(5, 200)                # mg/dL
    triglycerides = _num(20, 3000)    # mg/dL
    insulin = _num(0.5, 300)          # uIU/mL
    ast = _num(3, 2000)               # U/L
    alt = _num(3, 2000)               # U/L
    platelets = _num(0.1, 2000000)    # lakhs, x10^3/uL or /cumm


# Report value (canonical unit) -> the unit the calculators use.
_FROM_CANONICAL = {
    "creatinine": 1 / 88.42,   # umol/L -> mg/dL
    "glucose": 18.016,         # mmol/L -> mg/dL
    "crp": 10.0,               # mg/dL -> mg/L
    "wbc": 1.0,                # x10^3/uL
    "lymphocyte_pct": 1.0,
}


def from_latest_report(link, today=None):
    """Starting values from the person's own data: age today, sex and the
    newest blood report. Returns (initial, test) where test may be None."""
    participant = Participant.objects.get(pk=link.participant_id)
    initial = {"age": round(age_on(link.birth_date, today or date.today()), 1),
               "sex": participant.sex}
    test = participant.blood_tests.order_by("-day_offset", "-id").first()
    if test is None:
        return initial, None
    for marker, (value, unit) in test.report().items():
        if marker in _FROM_CANONICAL:
            canonical = to_canonical(marker, value, unit)
            initial[marker] = round(canonical * _FROM_CANONICAL[marker], 2)
    return initial, test


def run(values):
    """Work out every calculator whose inputs are all present.
    `values` is a dict like the form's cleaned_data (missing = None)."""
    v = {k: x for k, x in values.items() if x not in (None, "")}
    has = lambda *keys: all(k in v for k in keys)   # noqa: E731
    out = {}
    if has("creatinine", "age", "sex"):
        out["egfr"] = calc.egfr(v["creatinine"], v["age"], v["sex"])
    if has("glucose"):
        out["glucose"] = calc.glucose_band(v["glucose"])
    if has("crp"):
        out["crp"] = calc.crp_band(v["crp"])
    if has("wbc", "lymphocyte_pct"):
        out["lymphocytes"] = calc.lymphocyte_count(calc.wbc_in_thousands(v["wbc"]), v["lymphocyte_pct"])
    if has("weight", "height"):
        out["bmi"] = calc.bmi(v["weight"], v["height"])
    if has("waist", "height"):
        out["waist"] = calc.waist_to_height(v["waist"], v["height"])
    if has("total_chol", "hdl") and v["total_chol"] > v["hdl"]:
        out["non_hdl"] = calc.non_hdl(v["total_chol"], v["hdl"])
    if has("triglycerides", "hdl"):
        out["tg_hdl"] = calc.tg_hdl(v["triglycerides"], v["hdl"])
    if has("insulin", "glucose"):
        out["homa"] = calc.homa_ir(v["insulin"], v["glucose"])
    if has("age", "ast", "alt", "platelets"):
        out["fib4"] = calc.fib4(v["age"], v["ast"], v["alt"], calc.platelets_in_thousands(v["platelets"]))
    return out
