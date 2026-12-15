"""A small line chart of internal age against calendar age, drawn as SVG
by the template. Only the numbers are worked out here."""

WIDTH, HEIGHT = 320, 140
PAD_X, PAD_TOP, PAD_BOTTOM = 18, 12, 18


def trend(rows):
    """rows: History rows, oldest first. Returns what the template needs to
    draw the chart, or None when there is nothing to draw."""
    points = [(r["date"], r["result"].internal_age, r["age"]) for r in rows]
    if not points:
        return None
    values = [v for _, a, c in points for v in (a, c)]
    lo, hi = min(values), max(values)
    lo, hi = int(lo) - 1, int(hi) + 2          # a little room above and below
    first, last = points[0][0], points[-1][0]
    span = max((last - first).days, 1)

    def x(day):
        if len(points) == 1:
            return WIDTH / 2
        return PAD_X + (WIDTH - 2 * PAD_X) * (day - first).days / span

    def y(v):
        return PAD_TOP + (HEIGHT - PAD_TOP - PAD_BOTTOM) * (hi - v) / (hi - lo)

    inner = [(round(x(d), 1), round(y(a), 1)) for d, a, _ in points]
    calendar = [(round(x(d), 1), round(y(c), 1)) for d, _, c in points]
    mid = round((lo + hi) / 2)
    return {
        "width": WIDTH, "height": HEIGHT,
        "inner": inner,
        "inner_path": " ".join("%s,%s" % p for p in inner),
        "calendar_path": " ".join("%s,%s" % p for p in calendar),
        "grid": [{"y": round(y(v), 1), "ty": round(y(v) - 4, 1), "label": v} for v in (hi, mid, lo)],
        "first": first, "last": last, "single": len(points) == 1,
    }
