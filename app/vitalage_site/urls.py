"""Which web address goes to which page."""

from django.contrib import admin
from django.urls import include, path

from core import views
from coordinator import views as coordinator
from identity import views as identity
from payments import views as payments

urlpatterns = [
    path("", views.home, name="home"),
    path("dashboard/", views.my_dashboard, name="my_dashboard"),
    path("setup/", identity.setup, name="setup"),
    path("terms/", identity.terms, name="terms"),
    path("faq/", views.faq, name="faq"),
    path("disclaimer/", views.disclaimer, name="disclaimer"),
    path("plans/", views.plans, name="plans"),
    path("billing/", views.billing, name="billing"),
    path("billing/subscribe/", payments.subscribe, name="subscribe"),
    path("billing/checkout/<int:pk>/", payments.checkout, name="checkout"),
    path("billing/confirm/", payments.confirm, name="payment_confirm"),
    path("billing/cancel/", payments.cancel, name="cancel_plan"),
    path("billing/webhook/razorpay/", payments.webhook, name="razorpay_webhook"),
    path("view/", views.set_view, name="set_view"),
    path("results/", views.results, name="results"),
    path("results/<str:key>/", views.marker_guide, name="marker_guide"),
    path("calculators/", views.calculators, name="calculators"),
    path("science/", views.science, name="science"),
    # Screens 1-4: invite, sign in, consent, about you
    path("join/<str:token>/", identity.welcome, name="welcome"),
    path("signin/", identity.signin, name="signin"),
    path("signin/code/", identity.signin_code, name="signin_code"),
    path("signout/", identity.signout, name="signout"),
    path("consent/", identity.consent, name="consent"),
    path("about/", identity.about, name="about"),
    # Screens 5-7: add report, review, save, result
    path("report/", views.add_report, name="add_report"),
    path("report/review/", views.review, name="review"),
    path("report/save/", views.save_report, name="save_report"),
    path("report/<int:pk>/", views.result, name="result"),
    path("report/<int:pk>/delete/", views.delete_report, name="delete_report"),
    path("report/<int:pk>/summary.pdf", views.result_pdf, name="result_pdf"),
    # The AI report guide (off unless ADVISOR_PROVIDER is set; see core/advisor.py)
    path("report/<int:pk>/explain/", views.advisor_explain, name="advisor_explain"),
    path("guide/", views.advisor_consent, name="advisor_consent"),
    path("guide/settings/", views.advisor_settings, name="advisor_settings"),
    path("guide/chat/", views.advisor_chat, name="advisor_chat"),
    # Screens 8-11: history, fitness band, DNA test, my data and privacy
    path("history/", views.history, name="history"),
    path("band/", views.band, name="band"),
    path("dna/", views.dna, name="dna"),
    path("dna/<int:pk>/delete/", views.delete_dna, name="delete_dna"),
    path("my-data/", identity.my_data, name="my_data"),
    path("my-data/download/", identity.download_my_data, name="download_my_data"),
    path("my-data/recontact/", identity.change_recontact, name="change_recontact"),
    path("my-data/research/", identity.change_research, name="change_research"),
    path("my-data/withdraw/", identity.withdraw, name="withdraw"),
    path("my-data/delete/", identity.delete_account, name="delete_account"),
    # Screens 12-13: coordinator dashboard and export
    path("coordinator/", coordinator.dashboard, name="dashboard"),
    path("coordinator/export/", coordinator.export, name="export"),
    # Language picker (English / Bengali)
    path("i18n/", include("django.conf.urls.i18n")),
    path("health/", views.health, name="health"),
    path("admin/", admin.site.urls),
]
