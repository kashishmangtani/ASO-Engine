from django.urls import path

from . import views_calls, views_staff

# Staff only: sign-in and 2FA required (accounts.middleware), non-staff get a 404 (views_staff.staff_only).
urlpatterns = [
    path("staff/", views_staff.overview, name="staff_overview"),
    path("staff/customers/", views_staff.customers, name="staff_customers"),
    path("staff/orders/", views_staff.orders, name="staff_orders"),
    path("staff/leads/", views_staff.leads, name="staff_leads"),
    path("staff/security/", views_staff.security, name="staff_security"),
    path("staff/settings/", views_staff.site_settings, name="staff_settings"),
    path("staff/ai-spend/", views_staff.ai_spend, name="staff_ai_spend"),
    path("staff/funnel/", views_staff.funnel, name="staff_funnel"),
    path("staff/calls/", views_calls.calls, name="staff_calls"),
    path("staff/calls/outcome", views_calls.call_outcome, name="staff_call_outcome"),
    path("staff/calls/scan", views_calls.call_scan, name="staff_call_scan"),
    path("staff/calls/follow-up", views_calls.call_follow_up, name="staff_call_follow_up"),
]
