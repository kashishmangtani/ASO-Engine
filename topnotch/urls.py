from django.urls import include, path

urlpatterns = [
    path("", include("billing.urls")),
    path("", include("accounts.urls")),
    path("", include("core.urls")),
    path("", include("core.urls_staff")),
]

handler404 = "core.views.not_found"
handler500 = "core.views.server_error"
handler429 = "core.ratelimits.handler429"   # allauth's sign-in limits (rule 4)
