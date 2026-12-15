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
