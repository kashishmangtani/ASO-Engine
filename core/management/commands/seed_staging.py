"""Fake data for staging, so every page can be tried without real customers (production readiness item 26).

    python manage.py seed_staging            # add the fake companies, people, orders, reports and leads
    python manage.py seed_staging --reset    # remove them first, then add them again

Refuses to run unless SITE_ENVIRONMENT=staging or APP_ENV=development. Every fake address is on @seed.example.com
(a reserved domain that can't receive email) and has no password, so nobody can sign in as one. To see the
customer pages, sign up with your own address (it must be on STAGING_EMAIL_ALLOWLIST to get the code).
"""
import logging
from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from accounts.models import Membership, Organisation, ServiceProfile, User
from accounts.rls import system_access
from core.models import Lead, Order

DOMAIN = "@seed.example.com"
COMPANIES = [
    ("Riverside Dental Care", "riverside-dental.example", "Dentist", "Pune"),
    ("Hartley & Moss Solicitors", "hartleymoss.example", "Law firm", "Bengaluru"),
    ("Greenleaf Physio Clinic", "greenleaf-physio.example", "Physiotherapy", "Mumbai"),
]
PAGE = """<!doctype html><html lang="en"><head><title>{name}</title>
<meta name="description" content="{name}: {industry} in {city}."></head>
<body><h1>{name}</h1><p>{industry} in {city}. Book an appointment online.</p></body></html>"""


def fake_plan(audit: dict) -> dict:
    failing = [c for c in audit["checks"] if not c["passed"]]
    return {
        "summary": f"Sample report written by seed_staging: {len(failing)} checks to fix.",
        "explanations": [{"check": c["name"], "what_it_means": f"Sample explanation for {c['name']}.",
                          "why_it_matters": "Sample reason."} for c in audit["checks"]],
        "priorities": [{"title": f"Fix: {c['name']}", "checks": [c["name"]], "why": "Sample priority.",
                        "steps": [c["fix"] or "Sample step."], "impact": "high", "effort": "quick"}
                       for c in failing[:3]],
    }


class Command(BaseCommand):
    help = "Add fake customers, orders, reports and leads to staging (refuses on production)."

    def add_arguments(self, parser):
        parser.add_argument("--reset", action="store_true", help="Remove earlier fake data first.")

    def handle(self, *args, reset=False, **options):
        if not (settings.IS_STAGING or settings.APP_ENV == "development"):
            raise CommandError("seed_staging only runs on staging (SITE_ENVIRONMENT=staging) or in development.")
        from evals.cases import scan  # the real scanner on fixed pages, no network
        logging.getLogger("httpx2").setLevel(logging.WARNING)  # its stand-in replies would read like real requests

        with system_access("seed_staging: fake data on staging"), transaction.atomic():
            if reset:
                removed = self.remove()
                self.stdout.write(f"Removed {removed} earlier fake records.")
            if User.objects.filter(email__endswith=DOMAIN).exists():
                raise CommandError("Fake data is already there; use --reset to replace it.")
            now = timezone.now()
            for i, (name, site, industry, city) in enumerate(COMPANIES):
                slug = site.split(".")[0]
                owner = User.objects.create_user(email=f"{slug}{DOMAIN}", password=None, name=f"{name} owner")
                org = Organisation.objects.create(name=name)
                Membership.objects.create(user=owner, organisation=org, role=Membership.Role.OWNER)
                ServiceProfile.objects.create(organisation=org, brand_name=name, website=f"https://{site}/",
                                              industry=industry, locations=city)
                audit = scan(PAGE.format(name=name, industry=industry, city=city), url=f"https://{site}/")
                audit.pop("page_text", None)
                Order.objects.create(email=owner.email, website=site, currency="INR", amount=59900,
                                     status=Order.Status.PAID, paid_at=now - timedelta(days=i + 1),
                                     audit_data=audit, report=fake_plan(audit), report_model="seed_staging",
                                     report_generated_at=now - timedelta(days=i + 1),
                                     report_status=Order.ReportStatus.DONE)
                Order.objects.create(email=owner.email, website=site, currency="USD", amount=7999,
                                     product=Order.Product.SEARCH_AUDIT, organisation=org)
                Lead.objects.create(name=f"Enquiry for {name}", email=f"lead-{slug}{DOMAIN}", website=site,
                                    message="Sample enquiry from seed_staging.", source="contact")
        self.stdout.write(self.style.SUCCESS(
            f"Added {len(COMPANIES)} companies, each with an owner, a paid report, a pending order and a lead."))

    @staticmethod
    def remove() -> int:
        users = User.objects.filter(email__endswith=DOMAIN)
        orgs = Organisation.objects.filter(memberships__user__in=users).distinct()
        count = Order.objects.filter(email__endswith=DOMAIN).delete()[0]
        count += Lead.objects.filter(email__endswith=DOMAIN).delete()[0]
        count += orgs.delete()[0]
        count += users.delete()[0]
        return count
