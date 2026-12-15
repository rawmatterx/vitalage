"""Small helpers for showing numbers in templates."""

from django import template

register = template.Library()


@register.filter
def one(x):
    """One decimal place: 61.84 -> "61.8"."""
    return "%.1f" % x


@register.filter
def signed(x):
    """One decimal place with a sign: 3.84 -> "+3.8", -0.04 -> "0.0"."""
    s = "%+.1f" % x
    return "0.0" if s in ("+0.0", "-0.0") else s


@register.filter
def two(x):
    """Two decimal places: 1.184 -> "1.18"."""
    return "%.2f" % x


BAND_LABELS = {"resting_hr": "Resting heart rate", "steps": "Daily steps",
               "sleep_hours": "Sleep (hours)", "vo2max": "VO2max"}


@register.filter
def metric_label(metric):
    return BAND_LABELS.get(metric, metric)


@register.filter
def metric_value(value, metric):
    """Band medians: whole steps with a comma (8,267), one decimal for the rest."""
    if metric == "steps":
        return "{:,}".format(round(value))
    return "%.1f" % value


@register.filter
def double(x):
    """Lever widths are worked out as % of half a track; the new bars use a full track."""
    return min(100, round(2 * float(x), 1))


@register.filter
def absval(x):
    return abs(x)


@register.filter
def agepos(age):
    """Where an age sits on the 20-to-90 age line, as a % of its width."""
    try:
        return "%.1f" % max(0.0, min(100.0, (float(age) - 20.0) / 70.0 * 100.0))
    except (TypeError, ValueError):
        return "0"


@register.simple_tag
def gapspan(a, b):
    """left and width (in %) of the segment between two ages on the age line."""
    pa, pb = float(agepos(a)), float(agepos(b))
    lo, hi = min(pa, pb), max(pa, pb)
    return "left:%.1f%%;width:%.1f%%" % (lo, hi - lo)
