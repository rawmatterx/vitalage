"""My results by body system, and a plain guide for each of the 9 markers.

For each marker the bar shows three things, all from the app's own science:
- the usual lab range (phenoage.partial.NORMAL_RANGES),
- the part of that range that lowers internal age: from the typical healthy
  value (phenoage.explain.REFERENCE_PROFILE) to the lab limit on the side the
  internal age score rewards (the sign of its weight),
- the person's value.
Nothing here is a diagnosis; it says which way each marker pushes the score.
"""

from django.utils.translation import gettext_lazy as _

from phenoage.core import MARKERS
from phenoage.explain import REFERENCE_PROFILE
from phenoage.internal import _weights, FEATURES
from phenoage.partial import NORMAL_RANGES
from phenoage.units import factor

from .science import fmt, label  # noqa: F401  (fmt, label used by views)

SYSTEMS = [
    ("inflammation", _("Inflammation and immunity"), ["crp", "wbc", "lymphocyte_pct"]),
    ("sugar", _("Blood sugar"), ["glucose"]),
    ("liver", _("Liver and protein"), ["albumin", "alp"]),
    ("kidney", _("Kidney"), ["creatinine"]),
    ("red_cells", _("Red blood cells"), ["mcv", "rdw"]),
]

NAMES = {
    "albumin": _("Albumin"),
    "creatinine": _("Creatinine"),
    "glucose": _("Fasting glucose"),
    "crp": _("C-reactive protein (CRP)"),
    "lymphocyte_pct": _("Lymphocytes"),
    "mcv": _("Red cell size (MCV)"),
    "rdw": _("Red cell width (RDW)"),
    "alp": _("Alkaline phosphatase (ALP)"),
    "wbc": _("White cells (WBC)"),
}

GUIDES = {
    "albumin": {
        "what": _("The main protein in your blood. The liver makes it, and it carries hormones, medicines and calcium."),
        "age": _("Higher albumin, within the lab range, lowers your internal age. Low albumin often goes with illness, inflammation or poor nutrition."),
        "help": _("Enough protein in meals and treating any long-running illness. A low value is worth showing to your doctor."),
    },
    "creatinine": {
        "what": _("A waste product from muscles that the kidneys clear. It is used to estimate kidney filtration."),
        "age": _("It has only a small effect on internal age. Its main use is the kidney filtration (eGFR) calculator."),
        "help": _("Drinking enough water before the test, and controlling blood pressure and blood sugar to protect the kidneys."),
    },
    "glucose": {
        "what": _("Sugar in your blood after an overnight fast."),
        "age": _("Higher fasting glucose raises your internal age. A non-fasting test makes it look higher than it is."),
        "help": _("Regular activity, losing waist fat and fewer refined carbohydrates. 100 to 125 mg/dL fasting is prediabetes, and 126 or more on two tests is diabetes."),
    },
    "crp": {
        "what": _("A protein the liver releases when there is inflammation anywhere in the body. Labs often call the sensitive test hs-CRP."),
        "age": _("Higher CRP raises your internal age. Long-running low-grade inflammation is linked with heart disease and faster ageing."),
        "help": _("Regular moderate exercise, losing waist fat, stopping smoking, treating gum disease and steady sleep. Above 10 mg/L is usually a passing infection: test again when well."),
    },
    "lymphocyte_pct": {
        "what": _("The share of your white cells that are lymphocytes, the cells behind long-term immunity."),
        "age": _("A higher share, within the lab range, lowers your internal age. The share tends to fall with age and stress."),
        "help": _("Steady sleep and regular activity support it. A recent infection or steroid medicine can change it for a while."),
    },
    "mcv": {
        "what": _("The average size of your red blood cells."),
        "age": _("Larger red cells raise your internal age a little."),
        "help": _("Large cells can come with low vitamin B12 or folate, or with alcohol. Small cells can mean low iron. Your doctor can check why."),
    },
    "rdw": {
        "what": _("How much your red blood cells vary in size."),
        "age": _("A wider spread raises your internal age. RDW is one of the strongest blood signs of ageing."),
        "help": _("Treating low iron, B12 or folate often brings it down. It also rises with long-running inflammation."),
    },
    "alp": {
        "what": _("An enzyme from the liver, bile ducts and bones."),
        "age": _("Higher ALP raises your internal age a little."),
        "help": _("A high value can come from the liver, bile ducts or bones, and needs a doctor to tell which."),
    },
    "wbc": {
        "what": _("The total number of white blood cells, the body's defence cells."),
        "age": _("A higher count, even within the lab range, raises your internal age. It goes up with infection, smoking and inflammation."),
        "help": _("Stopping smoking and staying active help. A count raised by a recent infection settles in a few weeks."),
    },
}

_W = dict(zip(FEATURES, _weights("grimage2")))


def younger_side(marker):
    """The canonical part of the lab range that lowers internal age."""
    a, b = NORMAL_RANGES[marker]
    ref = REFERENCE_PROFILE[marker]
    return (a, ref) if _W[marker] > 0 else (ref, b)


def _pct(x, lo, hi):
    return max(0.0, min(100.0, 100.0 * (x - lo) / (hi - lo)))


def marker_row(marker, value, unit, years=None, history=()):
    """Everything the bar and the guide need for one marker, in the person's unit."""
    f = factor(marker, unit)
    canon = value * f
    a, b = NORMAL_RANGES[marker]
    ya, yb = younger_side(marker)
    span = b - a
    lo = max(0.0, min(a - 0.5 * span, canon))
    hi = max(b + 0.5 * span, canon * 1.05)
    if canon < a or canon > b:
        status, tone = _("Outside the lab range"), "out"
    elif ya <= canon <= yb:
        status, tone = _("On the side that lowers your internal age"), "good"
    else:
        status, tone = _("Normal for the lab, on the side that raises it"), "watch"
    points = ""
    hist = [h * 1.0 for h in history][-6:]
    if len(hist) >= 2:
        mn, mx = min(hist), max(hist)
        rng = (mx - mn) or 1.0
        n = len(hist) - 1
        points = " ".join("%.1f,%.1f" % (4 + 52 * i / n, 16 - 12 * (h - mn) / rng if mx != mn else 10)
                          for i, h in enumerate(hist))
    return {
        "key": marker, "name": NAMES[marker], "label": label(marker),
        "value": fmt(value), "unit": unit, "years": years,
        "status": status, "tone": tone,
        "lab": (fmt(a / f), fmt(b / f)), "younger": (fmt(ya / f), fmt(yb / f)),
        "pos": {"lab_a": round(_pct(a, lo, hi), 1), "lab_b": round(_pct(b, lo, hi), 1),
                "young_a": round(_pct(ya, lo, hi), 1), "young_b": round(_pct(yb, lo, hi), 1),
                "value": round(_pct(canon, lo, hi), 1)},
        "spark": points,
    }


def results_by_system(rows, levers=None):
    """Group the newest report's markers by body system. `rows` come from
    records.history (oldest first); `levers` from science.compute."""
    latest = rows[-1]["test"]
    report = latest.report()
    years = {}
    for lv in (levers or []):
        years[lv["label"]] = lv["years"]
    history = {m: [] for m in MARKERS}
    for r in rows:
        rep = r["test"].report()
        for m in MARKERS:
            if m in rep:
                history[m].append(rep[m][0] * factor(m, rep[m][1]))
    groups, counts = [], {"good": 0, "watch": 0, "out": 0, "missing": 0}
    for key, title, markers in SYSTEMS:
        items = []
        for m in markers:
            if m not in report:
                counts["missing"] += 1
                items.append({"key": m, "name": NAMES[m], "missing": True})
                continue
            v, u = report[m]
            row = marker_row(m, v, u, years.get(label(m)), history[m])
            counts[row["tone"]] += 1
            items.append(row)
        groups.append({"key": key, "title": title, "items": items})
    total = sum(counts.values()) or 1
    widths = {k: round(100.0 * counts[k] / total, 1) for k in counts}
    return groups, counts, widths
