from django.urls import path

from . import views

urlpatterns = [
    path("", views.landing, name="landing"),
    path("check", views.free_check, name="free_check"),
    path("check/<str:token>", views.check_result, name="check_result"),
    path("contact", views.contact, name="contact"),
    path("robots.txt", views.robots_txt, name="robots_txt"),
    path("healthz", views.healthz, name="healthz"),
]
