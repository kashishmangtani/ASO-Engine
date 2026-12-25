from django.urls import path

from . import views_staff

# Staff only: sign-in and 2FA required (accounts.middleware), non-staff get a 404 (views_staff.staff_only).
urlpatterns = [
    path("staff/ai-spend/", views_staff.ai_spend, name="staff_ai_spend"),
    path("staff/funnel/", views_staff.funnel, name="staff_funnel"),
]
