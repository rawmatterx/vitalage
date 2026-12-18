"""Pages of the VitalAge app.

Dashboard, Add report -> Check values -> Result, then Trends, Fitness band
and DNA. Only signed-in people who finished Setup (terms and About you) can
open these pages. A report is saved when the person confirms the values on
the Review screen; the lab file itself never reaches the server.
"""

import io
import json
from datetime import timedelta

from django.contrib import messages
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import translation
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext as _
from django.views.decorators.http import require_http_methods, require_POST

from identity.decorators import participant_required
from identity.models import AuditLog, ConsentRecord, PersonLink
from phenoage import phenoage
from phenoage.band import parse_rows
from phenoage.internal import internal_age
from phenoage.vitalage import VERSION
from research.models import BloodTest, DnaTest

from . import advisor, calculator_page, charts, chat, markers, records
from .forms import BandForm, DnaForm, ReportForm
from .pdf import summary_pdf
from .science import compute, review_rows

# The worked example from the README (age 58), values as printed on an Indian lab report.
EXAMPLE_AGE = 58
EXAMPLE_REPORT = {
    "albumin": (4.1, "g/dL"),
    "creatinine": (1.0, "mg/dL"),
    "glucose": (112, "mg/dL"),
    "crp": (3.5, "mg/L"),
    "lymphocyte_pct": (24, "%"),
    "mcv": (93, "fL"),
    "rdw": (14.1, "%"),
    "alp": (96, "U/L"),
    "wbc": (8400, "cells/cumm"),
}


def example_result():
    """Internal age and PhenoAge for the fixed example, rounded for display."""
    inner = internal_age(EXAMPLE_AGE, EXAMPLE_REPORT)
    pheno = phenoage(EXAMPLE_AGE, EXAMPLE_REPORT)
    return {
        "age": EXAMPLE_AGE,
        "internal_age": round(inner.internal_age, 1),
        "gap": round(inner.gap, 1),
        "phenoage": round(pheno.phenoage, 1),
    }


def home(request):
    """The public landing page. Signed-in people get a button to their dashboard."""
    return render(request, "core/home.html", {"example": example_result(), "version": VERSION})


def faq(request):
    """Questions and answers, open to anyone."""
    return render(request, "core/faq.html")


def disclaimer(request):
    """The medical disclaimer, open to anyone."""
    return render(request, "core/disclaimer.html")


def science(request):
    """How internal age, pace, Fitness Age, VitalAge and the calculators are worked out. Open to anyone."""
    return render(request, "core/science.html")


def plans(request):
    """The plans and prices. Buying happens on the Billing page, once payments are on."""
    from payments import services
    return render(request, "core/plans.html", {"payments_on": services.payments_on()})


VIEWS = ("phone", "desktop")


@require_POST
def set_view(request):
    """Phone view or desktop view, remembered in this browser for a year.
    Pressing the view that is already chosen goes back to automatic."""
    choice = request.POST.get("view", "")
    current = request.COOKIES.get("va_view", "auto")
    if choice not in VIEWS or choice == current:
        choice = "auto"
    nxt = request.POST.get("next") or "/"
    from django.utils.http import url_has_allowed_host_and_scheme
    if not nxt.startswith("/") or not url_has_allowed_host_and_scheme(
            nxt, allowed_hosts=None, require_https=False) or "\\" in nxt:
        nxt = "/"
    response = redirect(nxt)
    response.set_cookie("va_view", choice, max_age=365 * 24 * 3600, samesite="Lax",
                        secure=request.is_secure())
    return response


@participant_required
def billing(request):
    """Billing: the person's plan, the plans for sale (once Razorpay keys are
    set), and receipts. The free beta works the same whether or not anyone pays."""
    from payments import services
    from payments.plans import PLANS
    from payments.models import Subscription
    on = services.payments_on()
    sub, receipts = None, []
    # With payments off the payment tables are never read, so the page works
    # even before the payments migration has run on the database.
    if on:
        # A checkout that was just paid may not have reached us yet: ask Razorpay.
        for waiting in Subscription.objects.filter(account=request.user, status="authenticated")[:1]:
            services.refresh(waiting)
        sub = services.current(request.user)
        receipts = services.receipts(request.user)
    return render(request, "core/billing.html", {
        "sub": sub, "plan_name": PLANS[sub.plan]["name"] if sub else "",
        "payments_on": on, "test_mode": services.mode() == "test",
        "family_on_sale": PLANS["family"]["on_sale"], "plus_on_sale": PLANS["plus"]["on_sale"],
        "receipts": receipts,
    })


@participant_required
def results(request):
    """My results: the newest report's 9 markers grouped by body system, with
    the lab range, the side that lowers internal age, and the trend."""
    context = records.history(request.user)
    rows = context["rows"]
    if not rows:
        return render(request, "core/results.html", {"empty": True})
    latest = rows[-1]
    r = compute(latest["test"].age, latest["test"].report())
    groups, counts, widths = markers.results_by_system(rows, r.get("levers"))
    return render(request, "core/results.html", {
        "latest": latest, "groups": groups, "counts": counts, "widths": widths,
        "n_reports": len(rows),
    })


@participant_required
def marker_guide(request, key):
    """A plain guide to one marker, with the person's own values."""
    if key not in markers.GUIDES:
        raise Http404
    context = records.history(request.user)
    rows = context["rows"]
    mine, past = None, []
    for r in rows:
        rep = r["test"].report()
        if key in rep:
            past.append({"date": r["date"], "value": markers.fmt(rep[key][0]), "unit": rep[key][1]})
    if rows and key in rows[-1]["test"].report():
        latest = rows[-1]
        v, u = latest["test"].report()[key]
        r = compute(latest["test"].age, latest["test"].report())
        years = {lv["label"]: lv["years"] for lv in r.get("levers", [])}
        mine = markers.marker_row(key, v, u, years.get(markers.label(key)))
        mine["date"] = latest["date"]
    group = next(g for g in markers.SYSTEMS if key in g[2])
    related = [{"key": m, "name": markers.NAMES[m]} for m in group[2] if m != key]
    return render(request, "core/marker_guide.html", {
        "key": key, "name": markers.NAMES[key], "guide": markers.GUIDES[key],
        "system": group[1], "mine": mine, "past": list(reversed(past)), "related": related,
        "lab": markers.NORMAL_RANGES[key],
    })


@participant_required
def my_dashboard(request):
    """Home for a signed-in customer: latest result, trend and the next step."""
    context = records.history(request.user)
    rows = context["rows"]
    latest = rows[-1] if rows else None
    context.update({
        "latest": latest,
        "latest_r": compute(latest["test"].age, latest["test"].report()) if latest else None,
        "chart": charts.trend(rows),
        "change": (rows[-1]["result"].internal_age - rows[-2]["result"].internal_age)
                  if len(rows) >= 2 else None,
        "first_date": rows[0]["date"] if rows else None,
        "pace_unlock": (rows[0]["date"] + timedelta(days=366)) if rows else None,
        "latest_fitness": next((f for f in reversed(context["fitness"]) if f["result"]), None),
    })
    return render(request, "core/dashboard.html", context)


def report_form(request, data=None, **kwargs):
    return ReportForm(data, born=records.link_for(request.user).birth_date, **kwargs)


@participant_required
@require_http_methods(["GET", "POST"])
def add_report(request):
    """Screen 5. A POST here comes from "Edit values" on the Review screen and
    simply puts the values back in the form."""
    form = report_form(request, request.POST if request.method == "POST" else None)
    if request.method == "POST":
        form.is_valid()   # show any problems next to the boxes
    return render(request, "core/add_report.html", {"form": form})


@participant_required
@require_POST
def review(request):
    """Screen 6: show the values back, as printed, before saving."""
    form = report_form(request, request.POST)
    if not form.is_valid():
        return render(request, "core/add_report.html", {"form": form})
    data = form.cleaned_data
    return render(request, "core/review.html", {
        "form": form,
        "rows": review_rows(data["report"]),
        "age": data["age"],
        "test_date": data["test_date"],
        "fasting": data["fasting"],
    })


@participant_required
@require_POST
def save_report(request):
    """The person confirmed the values: check them again, save, show the result."""
    form = report_form(request, request.POST)
    if not form.is_valid():
        return render(request, "core/add_report.html", {"form": form})
    test = records.save_blood_test(request.user, form.cleaned_data)
    if advisor.enabled() and advisor.has_consent(request.user):
        # The guide writes its explanation straight away. If it can't, the
        # report is still saved and the Result page offers to try again.
        try:
            advisor.explain(request.user, test)
        except advisor.AdvisorError:
            pass
    return redirect("result", pk=test.pk)


@participant_required
def result(request, pk):
    """Screen 7: the result of one saved test."""
    try:
        test = records.get_test(request.user, pk)
    except BloodTest.DoesNotExist:
        raise Http404
    link = records.link_for(request.user)
    context = {
        "test": test,
        "r": compute(test.age, test.report()),
        "test_date": records.test_date(link, test),
        "fasting": test.fasting,
    }
    context.update(advisor.context(request.user, test))
    return render(request, "core/result.html", context)


@participant_required
@require_http_methods(["GET", "POST"])
def advisor_consent(request):
    """The AI report guide's own consent screen. `report` says which result
    to explain (and go back to) once the person agrees."""
    if not advisor.enabled():
        raise Http404
    report = request.POST.get("report") or request.GET.get("report") or ""
    # Where to go back to after agreeing from the chat box on another page.
    next_page = request.POST.get("next") or request.GET.get("next") or ""
    if not url_has_allowed_host_and_scheme(next_page, allowed_hosts={request.get_host()},
                                           require_https=request.is_secure()):
        next_page = ""
    test = None
    if report.isdigit():
        try:
            test = records.get_test(request.user, int(report))
        except BloodTest.DoesNotExist:
            test = None
    error = ""
    if request.method == "POST":
        if request.POST.get("agree") != "on":
            error = "Tick the box to turn on %s, or go back." % advisor.name()
        else:
            advisor.grant(request.user)
            if test is None:
                messages.success(request, "%s is on." % advisor.name())
                return redirect(next_page or "my_data")
            try:
                advisor.explain(request.user, test)
            except advisor.AdvisorError as exc:
                messages.error(request, str(exc))
            return redirect("result", pk=test.pk)
    return render(request, "core/advisor_consent.html", {
        "advisor_name": advisor.name(), "points": advisor.consent_points(),
        "test": test, "error": error, "already_on": advisor.agreed_to_current(request.user),
        "renew": advisor.has_consent(request.user), "next": next_page,
    })


@participant_required
@require_POST
def advisor_explain(request, pk):
    """Ask the guide to explain one saved report (made once, then kept)."""
    if not advisor.enabled():
        raise Http404
    try:
        test = records.get_test(request.user, pk)
    except BloodTest.DoesNotExist:
        raise Http404
    if not advisor.has_consent(request.user):
        return redirect("%s?report=%d" % (reverse("advisor_consent"), test.pk))
    try:
        advisor.explain(request.user, test)
    except advisor.AdvisorError as exc:
        messages.error(request, str(exc))
    return redirect("result", pk=test.pk)


@participant_required
@require_POST
def advisor_settings(request):
    """The on/off switch in Account and privacy. Off deletes the explanations."""
    if request.POST.get("advisor") == "on":
        return redirect("advisor_consent")
    if advisor.has_consent(request.user):
        advisor.revoke(request.user, records.link_for(request.user))
        messages.success(request, "%s is off, and its explanations are deleted." % advisor.name())
    return redirect("my_data")


@participant_required
def result_pdf(request, pk):
    """The Results screen as a one-page PDF the person can choose to show a doctor."""
    try:
        test = records.get_test(request.user, pk)
    except BloodTest.DoesNotExist:
        raise Http404
    link = records.link_for(request.user)
    day = records.test_date(link, test)
    pdf = summary_pdf(compute(test.age, test.report()), day, test.fasting)
    response = HttpResponse(pdf, content_type="application/pdf")
    response["Content-Disposition"] = 'attachment; filename="vitalage-summary-%s.pdf"' % day.isoformat()
    return response


@participant_required
@require_POST
def delete_report(request, pk):
    try:
        test = records.get_test(request.user, pk)
    except BloodTest.DoesNotExist:
        raise Http404
    test.delete()
    AuditLog.record(request.user, "blood_test_deleted")
    messages.success(request, "The report was deleted.")
    return redirect("history")


@participant_required
def history(request):
    """Screen 8: every saved test, band months, and pace once it can be trusted."""
    context = records.history(request.user)
    context["chart"] = charts.trend(context["rows"])
    rows = context["rows"]
    context["pace_unlock"] = (rows[0]["date"] + timedelta(days=366)) if rows else None
    return render(request, "core/history.html", context)


@participant_required
@require_http_methods(["GET", "POST"])
def dna(request):
    """Screen 10: enter a DNA-age result, and see the pilot checklist."""
    link = records.link_for(request.user)
    if link.anchor_date is None:
        return render(request, "core/dna.html", {"needs_blood": True})
    form = DnaForm(request.POST) if request.method == "POST" else DnaForm()
    if request.method == "POST" and form.is_valid():
        records.save_dna(request.user, form.cleaned_data)
        AuditLog.record(request.user, "dna_saved")
        messages.success(request, "Your DNA test result is saved.")
        return redirect("dna")
    tests = records.dna_list(link)
    rows = records.history(request.user)["rows"]
    blood_latest = ({"date": rows[-1]["date"], "internal_age": rows[-1]["result"].internal_age}
                    if rows else None)
    return render(request, "core/dna.html", {"form": form, "tests": tests,
                                             "blood_latest": blood_latest,
                                             "dna_latest": max(tests, key=lambda d: d["test"].day_offset) if tests else None})


@participant_required
@require_POST
def delete_dna(request, pk):
    link = records.link_for(request.user)
    deleted, _ = DnaTest.objects.filter(pk=pk, participant_id=link.participant_id).delete()
    if not deleted:
        raise Http404
    AuditLog.record(request.user, "dna_deleted")
    return redirect("dna")


@participant_required
@require_http_methods(["GET", "POST"])
def band(request):
    """Screen 9: upload daily band data. Only monthly medians are kept."""
    link = records.link_for(request.user)
    if link.anchor_date is None:
        return render(request, "core/band.html", {"needs_blood": True})
    form = BandForm(request.POST, request.FILES) if request.method == "POST" else BandForm()
    context = {"form": form}
    if request.method == "POST" and form.is_valid():
        upload = form.cleaned_data["file"]
        try:
            text = upload.read().decode("utf-8-sig")
            rows = parse_rows(io.StringIO(text))
        except (UnicodeDecodeError, ValueError, KeyError) as exc:
            form.add_error("file", "Could not read this file: %s" % exc)
        else:
            summary, fitness = records.save_band(request.user, rows,
                                                 form.cleaned_data["device_model"])
            AuditLog.record(request.user, "band_saved")
            context.update({"summary": summary, "fitness": fitness, "saved_days": len(rows)})
    return render(request, "core/band.html", context)


@require_http_methods(["GET", "POST"])
def calculators(request):
    """Health calculators. Open to anyone. For a signed-in customer the boxes
    start with their age, sex and newest blood report. Nothing typed is saved."""
    initial, test, test_day = {}, None, None
    if request.user.is_authenticated and getattr(request.user, "link", None):
        link = records.link_for(request.user)
        initial, test = calculator_page.from_latest_report(link)
        test_day = records.test_date(link, test) if test else None
    if request.method == "POST":
        form = calculator_page.CalculatorForm(request.POST)
        answers = calculator_page.run(form.cleaned_data) if form.is_valid() else {}
    else:
        form = calculator_page.CalculatorForm(initial=initial)
        answers = calculator_page.run(initial)
    return render(request, "core/calculators.html", {
        "form": form, "a": answers, "test_day": test_day,
        "fasting": test.fasting if test else None,
    })


def health(request):
    """A tiny check the hosting service calls to see the app is alive."""
    return JsonResponse({"status": "ok"})


@require_POST
def advisor_chat(request):
    """One question to Nadi's chat box (core/chat.py). JSON in, JSON out."""
    if not advisor.enabled():
        raise Http404
    language = translation.get_language() or "en"
    language = "bn" if language.startswith("bn") else "en"
    with translation.override(language):
        if not request.user.is_authenticated:
            return JsonResponse({"error": _("Please sign in to ask %(name)s.") % {"name": advisor.name()},
                                 "signin": True}, status=403)
        if (not ConsentRecord.has_access(request.user)
                or not PersonLink.objects.filter(account=request.user).exists()):
            return JsonResponse({"error": _("Please finish setting up your account first.")}, status=403)
        if not chat.ready(request.user):
            return JsonResponse({"error": _("Turn on %(name)s first.") % {"name": advisor.name()},
                                 "needs_consent": True}, status=403)
        try:
            data = json.loads(request.body or b"{}")
        except ValueError:
            data = None
        if not isinstance(data, dict):
            return JsonResponse({"error": _("Type a question first.")}, status=400)
        try:
            reply = chat.answer(request.user, data.get("question"), data.get("history"),
                                bool(data.get("use_report")), data.get("page", ""), language)
        except advisor.AdvisorError as exc:
            return JsonResponse({"error": str(exc)}, status=400)
    return JsonResponse(reply)
