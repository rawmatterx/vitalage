"""Sign in or sign up, Setup, Account and privacy, and the old invite link.

How someone gets in (customer beta):
1. /signin/ -> email -> 6-digit code. An email we have not seen before gets a
   new account, so signing in and signing up are the same two steps.
2. First time only: /setup/ -> agree to the terms (and optionally to research
   use), then date of birth, sex and smoking. Then the dashboard.

The invite link (/join/<token>/) from the pilot still works.
"""

import json
import logging
import smtplib

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login, logout
from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.utils import timezone, translation
from django.views.decorators.http import require_POST

from research.models import Participant

from core import advisor, records

from . import privacy
from .crypto import encrypt
from .decorators import next_step
from .emails import send_code
from .forms import SEX_CHOICES, SMOKING_CHOICES, CodeForm, EmailForm, SetupForm
from .models import Account, AuditLog, ConsentRecord, ConsentVersion, Invite, PersonLink, SignInCode

logger = logging.getLogger(__name__)
BACKEND = "identity.backends.EmailBackend"
SESSION_KEY = "signin_account"


def welcome(request, token):
    """Screen 1, opened from the invite email."""
    invite = Invite.find_valid(token)
    if invite is None:
        return render(request, "identity/invite_invalid.html", status=404)
    if request.method == "POST":
        with transaction.atomic():
            account = Account.objects.for_email(invite.email)
            if account is None:
                account = Account.objects.create_user(invite.email,
                                                      language=translation.get_language())
            invite.used_at = timezone.now()
            invite.save(update_fields=["used_at"])
            AuditLog.record(account, "invite_used", "invite #%s" % invite.pk)
        login(request, account, backend=BACKEND)
        return redirect(next_step(account))
    # First visit: show the page in the language the coordinator chose for this
    # person, and remember it. The language picker can change it any time.
    first_visit = settings.LANGUAGE_COOKIE_NAME not in request.COOKIES
    if first_visit:
        translation.activate(invite.language)
    response = render(request, "identity/welcome.html", {"token": token})
    if first_visit:
        response.set_cookie(settings.LANGUAGE_COOKIE_NAME, invite.language,
                            max_age=365 * 24 * 3600, samesite="Lax")
    return response


def signin(request):
    """Screen 2, first half: ask for the email address."""
    if request.user.is_authenticated:
        return redirect(next_step(request.user))
    form = EmailForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        email = form.cleaned_data["email"]
        account = Account.objects.for_email(email)
        if account is None:
            # Open sign-up: a new email gets a new, empty account. It holds
            # nothing until the person types the code and finishes Setup.
            account = Account.objects.create_user(email, language=translation.get_language())
            AuditLog.record(account, "account_created")
        request.session[SESSION_KEY] = None
        request.session["signin_email"] = account.email if account.is_active else ""
        if account.is_active:
            request.session[SESSION_KEY] = account.pk
            code = SignInCode.issue(account)
            if code:
                try:
                    send_code(account.email, code, account.language)
                except (OSError, smtplib.SMTPException):
                    # The mail service is down or not set up. Say so plainly
                    # rather than failing the whole page.
                    logger.exception("Could not send a sign-in code")
                    request.session[SESSION_KEY] = None
                    form.add_error(None, translation.gettext(
                        "We could not send the email just now. Please try again in a few minutes."))
                    return render(request, "identity/signin.html", {"form": form}, status=503)
        return redirect("signin_code")
    return render(request, "identity/signin.html", {"form": form})


def signin_code(request):
    """Screen 2, second half: type the 6-digit code from the email."""
    if SESSION_KEY not in request.session:
        return redirect("signin")
    form = CodeForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        account = Account.objects.filter(pk=request.session.get(SESSION_KEY) or 0,
                                         is_active=True).first()
        if account and SignInCode.verify(account, form.cleaned_data["code"]):
            del request.session[SESSION_KEY]
            login(request, account, backend=BACKEND)
            AuditLog.record(account, "signin")
            return redirect(next_step(account))
        form.add_error("code", translation.gettext(
            "That code did not work. Check the latest email, or ask for a new code."))
    return render(request, "identity/signin_code.html",
                  {"form": form, "email": request.session.get("signin_email", "")})


@require_POST
def signout(request):
    logout(request)
    return redirect("home")


def consent(request):
    """Old address of the consent screen: Setup now does this."""
    return redirect("setup")


def about(request):
    """Old address of the About you screen: Setup now does this."""
    return redirect("setup")


def setup(request):
    """First visit only: agree to the terms, then About you, on one screen."""
    if not request.user.is_authenticated:
        return redirect("signin")
    if request.user.role in ("coordinator", "admin"):
        return redirect("dashboard")
    needs_terms = not ConsentRecord.has_access(request.user)
    needs_about = not PersonLink.objects.filter(account=request.user).exists()
    if not needs_terms and not needs_about:
        return redirect("my_dashboard")
    version = ConsentVersion.current(translation.get_language())
    if version is None:
        return render(request, "identity/consent_missing.html", status=503)
    form = SetupForm(request.POST if request.method == "POST" else None,
                     needs_about=needs_about, needs_terms=needs_terms)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        with transaction.atomic():
            if needs_terms:
                for purpose in ("terms", "research"):
                    if data[purpose]:
                        ConsentRecord.objects.create(account=request.user, consent_version=version,
                                                     purpose=purpose)
                        AuditLog.record(request.user, "consent_granted",
                                        "%s v%s %s" % (purpose, version.version, version.language))
            if needs_about:
                link = PersonLink.objects.create(
                    account=request.user,
                    birth_date_encrypted=encrypt(data["birth_date"].isoformat()))
                Participant.objects.create(participant_id=link.participant_id,
                                           birth_year=data["birth_date"].year,
                                           sex=data["sex"], smoking=data["smoking"])
                AuditLog.record(request.user, "about_saved")
        return redirect("my_dashboard")
    return render(request, "identity/setup.html", {"form": form, "version": version,
                                                   "needs_about": needs_about,
                                                   "needs_terms": needs_terms})


def terms(request):
    """Terms of use and privacy: the current consent wording, readable by anyone."""
    version = ConsentVersion.current(translation.get_language())
    return render(request, "identity/terms.html", {"version": version})


def my_data(request):
    """Screen 11: download, change consent, withdraw, delete."""
    if not request.user.is_authenticated:
        return redirect("signin")
    link = PersonLink.objects.filter(account=request.user).first()
    tests = records.tests_for(link).count() if link else 0
    participant = link and Participant.objects.get(pk=link.participant_id)
    months = participant.band_months.count() if link else 0
    dna = participant.dna_tests.count() if link else 0
    return render(request, "identity/my_data.html", {
        "link": link, "tests": tests, "months": months, "dna": dna,
        "participant": participant or None,
        # The same translated words as the Setup screen ("Never smoked", not "Never").
        "sex_label": dict(SEX_CHOICES).get(participant.sex, "") if link else "",
        "smoking_label": dict(SMOKING_CHOICES).get(participant.smoking, "") if link else "",
        "in_research": ConsentRecord.in_research(request.user),
        "recontact": ConsentRecord.has_active(request.user, "recontact"),
        "advisor_on": advisor.enabled(),
        "advisor_name": advisor.name(),
        "advisor_consent": ConsentRecord.has_active(request.user, advisor.PURPOSE),
    })


def download_my_data(request):
    if not request.user.is_authenticated:
        return redirect("signin")
    AuditLog.record(request.user, "data_downloaded")
    body = json.dumps(records.export(request.user), indent=2, ensure_ascii=False)
    response = HttpResponse(body, content_type="application/json; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="vitalage-my-data.json"'
    return response


@require_POST
def change_research(request):
    """Turn the optional research use on or off. Turning it off keeps the
    person's own data (they still use the app); it only leaves the export."""
    if not request.user.is_authenticated:
        return redirect("signin")
    want = request.POST.get("research") == "on"
    has = ConsentRecord.in_research(request.user)
    if want and not has:
        version = ConsentVersion.current(request.user.language) or ConsentVersion.current("en")
        ConsentRecord.objects.create(account=request.user, consent_version=version, purpose="research")
        AuditLog.record(request.user, "consent_granted", "research")
    elif has and not want:
        ConsentRecord.objects.filter(account=request.user, purpose__in=ConsentRecord.RESEARCH,
                                     withdrawn_at__isnull=True).update(withdrawn_at=timezone.now())
        AuditLog.record(request.user, "consent_withdrawn", "research")
    messages.success(request, translation.gettext("Your choice is saved."))
    return redirect("my_data")


@require_POST
def change_recontact(request):
    """Turn the optional "contact me about follow-up" consent on or off."""
    if not request.user.is_authenticated:
        return redirect("signin")
    want = request.POST.get("recontact") == "on"
    has = ConsentRecord.has_active(request.user, "recontact")
    if want and not has:
        version = ConsentVersion.current(request.user.language) or ConsentVersion.current("en")
        ConsentRecord.objects.create(account=request.user, consent_version=version,
                                     purpose="recontact")
        AuditLog.record(request.user, "consent_granted", "recontact")
    elif has and not want:
        ConsentRecord.objects.filter(account=request.user, purpose="recontact",
                                     withdrawn_at__isnull=True).update(withdrawn_at=timezone.now())
        AuditLog.record(request.user, "consent_withdrawn", "recontact")
    messages.success(request, translation.gettext("Your choice is saved."))
    return redirect("my_data")


def withdraw(request):
    """Asks once, then deletes the research data and signs the person out."""
    if not request.user.is_authenticated:
        return redirect("signin")
    if request.method == "POST":
        privacy.withdraw(request.user)
        logout(request)
        return render(request, "identity/left.html", {"deleted_account": False})
    return render(request, "identity/confirm_leave.html", {"delete_account": False})


def delete_account(request):
    if not request.user.is_authenticated:
        return redirect("signin")
    if request.method == "POST":
        privacy.delete_account(request.user)
        logout(request)
        return render(request, "identity/left.html", {"deleted_account": True})
    return render(request, "identity/confirm_leave.html", {"delete_account": True})
