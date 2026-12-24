"""Account and customer-area URLs.

Public (rule 2, each covered by accounts/tests): sign in, sign up, password reset, sign-in by
email code and the code-confirmation steps that follow them. Everything else requires login;
accounts/tests/test_routes.py fails if a new URL is reachable without signing in.
"""
from django.urls import include, path

from . import views

urlpatterns = [
    path("app/", views.dashboard, name="dashboard"),
    path("account/", views.account_overview, name="account_overview"),
    path("account/data/", views.account_data, name="account_data"),
    path("account/data/export/", views.account_data_export, name="account_data_export"),
    path("account/delete/", views.account_delete, name="account_delete"),
    # Our CAPTCHA-gated versions take these URL names first; allauth's own patterns follow.
    path("account/login/", views.login, name="account_login"),
    path("account/signup/", views.signup, name="account_signup"),
    path("account/password/reset/", views.password_reset, name="account_reset_password"),
    path("account/login/code/", views.request_login_code, name="account_request_login_code"),
    path("account/2fa/", include("allauth.mfa.urls")),
    path("account/", include("allauth.account.urls")),
]
