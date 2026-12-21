"""Billing URLs. All require sign-in (rule 2); accounts/tests/test_routes.py checks it."""
from django.urls import path

from . import views

urlpatterns = [
    path("app/checkout/", views.checkout, name="checkout"),
    path("app/setup/", views.setup, name="service_setup"),
    path("account/billing/", views.billing, name="billing"),
    path("account/billing/cancel/", views.cancel, name="billing_cancel"),
]
