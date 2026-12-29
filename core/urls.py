from django.urls import path, re_path

from . import views, views_audit, views_calls, views_telemetry

# Every route here is public by design (rule 2): each view is marked @login_not_required, listed in
# docs/routes.md, rate limited where it does work, and covered by tests.
urlpatterns = [
    path("", views.landing, name="landing"),
    path("check", views.free_check, name="free_check"),
    path("check/<str:token>", views.check_result, name="check_result"),
    path("contact", views.contact, name="contact"),
    re_path(r"^(?P<page>how-it-works|services|pricing|faq)$", views.marketing_page, name="marketing_page"),
    re_path(r"^(?P<page>terms|privacy|refunds)$", views.legal_page, name="legal"),
    # Paid one-off audit
    path("audit", views_audit.audit_order, name="audit_order"),
    path("audit/pay/<str:token>", views_audit.audit_pay, name="audit_pay"),
    path("audit/callback", views_audit.audit_callback, name="audit_callback"),
    path("audit/r/<str:token>", views_audit.audit_report, name="audit_report"),
    path("webhooks/razorpay", views_audit.razorpay_webhook, name="razorpay_webhook"),
    # Free discovery call
    path("call/", views_calls.call_page, name="call_page"),
    path("webhooks/cal", views_calls.cal_webhook, name="cal_webhook"),
    path("robots.txt", views.robots_txt, name="robots_txt"),
    path("healthz", views.healthz, name="healthz"),
    path("readyz", views.readyz, name="readyz"),
    path("client-errors", views_telemetry.client_errors, name="client_errors"),
]
