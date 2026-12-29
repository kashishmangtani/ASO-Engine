from django.urls import path

from . import views_calls, views_staff

# Staff only: sign-in and 2FA required (accounts.middleware), non-staff get a 404 (views_staff.staff_only).
urlpatterns = [
    path("staff/ai-spend/", views_staff.ai_spend, name="staff_ai_spend"),
    path("staff/funnel/", views_staff.funnel, name="staff_funnel"),
    path("staff/calls/", views_calls.calls, name="staff_calls"),
    path("staff/calls/outcome", views_calls.call_outcome, name="staff_call_outcome"),
    path("staff/calls/scan", views_calls.call_scan, name="staff_call_scan"),
    path("staff/calls/follow-up", views_calls.call_follow_up, name="staff_call_follow_up"),
]
