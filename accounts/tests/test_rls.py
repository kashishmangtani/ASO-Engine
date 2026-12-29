"""Rule 1: Postgres row-level security keeps organisations apart even when app code forgets to filter.

These tests need a database role that obeys the policies (not a superuser, no BYPASSRLS): CI and the
local instructions in docs/16-security.md create one. Run as a superuser, the first test fails.
"""
import re
from pathlib import Path

from django.apps import apps
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.db import DatabaseError, connection, transaction
from django.http import HttpResponse
from django.test import RequestFactory, TestCase

from accounts import rls
from accounts.models import Membership, Organisation, ServiceProfile
from billing.models import RazorpayPlan, Subscription, SubscriptionCharge
from core.models import AiSpend, Order

User = get_user_model()
ROOT = Path(settings.BASE_DIR)

# Every place allowed to act across organisations, with its reason. Adding one is a security review
# decision (rule 17): add it here in the same PR and explain it in the PR's Security review section.
ALLOWED_SYSTEM_ACCESS = {
    ("core/watch.py", "health watch: counts across organisations for alerts"),
    ("accounts/forms.py", "sign-up: create the new organisation and its owner"),
    ("core/views_audit.py", "self-serve audit order: belongs to no organisation, reached by its token"),
    ("core/views_audit.py", "private token link: the token is the proof of access (rule 8)"),
    ("core/views_audit.py", "Razorpay redirect: signature-checked, then finds the order by link id and reference"),
    ("core/views_audit.py", "signed Razorpay webhook: updates any organisation's order or subscription (rule 19)"),
    ("core/ai_budget.py", "ai budget: totals across organisations"),
    ("core/ai_budget.py", "ai budget: reserve a call"),
    ("core/ai_budget.py", "ai budget: settle a call"),
    ("core/management/commands/purge_old_data.py", "nightly retention: delete expired unpaid orders"),
    ("core/tasks.py", "background report job: finds the paid order by the id our own code queued"),
    ("accounts/personal_data.py", "personal data: orders bought with the person's own verified email"),
    ("core/views_staff.py", "staff ai spend page: totals across organisations, staff with 2FA only"),
    ("core/views_staff.py", "staff admin pages: read-only lists across organisations, staff with 2FA only"),
    ("core/management/commands/seed_staging.py", "seed_staging: fake data on staging"),
    ("core/management/commands/seed_pentest.py", "seed_pentest: test accounts on staging"),
}

# Models that point at an organisation's data but hold none of it themselves.
NOT_TENANT_DATA = {
    "core.webhookevent": "Razorpay event ids and outcomes only; read by no customer view",
}


def _org_owned(model) -> bool:
    if model is Organisation:
        return True
    for field in model._meta.concrete_fields:
        target = getattr(field, "related_model", None)
        if target is Organisation:
            return True
        if target is not None and target is not model and any(
                getattr(f, "related_model", None) is Organisation and not f.null
                for f in target._meta.concrete_fields):
            return True
    return False


class RowLevelSecurityTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.org_a = Organisation.objects.create(name="Clinic A")
        cls.org_b = Organisation.objects.create(name="Clinic B")
        cls.alice = User.objects.create_user("alice@a.example", "pw-alice-123456")
        cls.bob = User.objects.create_user("bob@b.example", "pw-bob-1234567")
        Membership.objects.create(user=cls.alice, organisation=cls.org_a, role=Membership.Role.OWNER)
        Membership.objects.create(user=cls.bob, organisation=cls.org_b, role=Membership.Role.OWNER)
        plan = RazorpayPlan.objects.create(plan_key="starter", period="monthly", currency="USD", amount=1499,
                                           razorpay_plan_id="plan_TESTRLS0000001")
        for org, n in ((cls.org_a, 1), (cls.org_b, 2)):
            ServiceProfile.objects.create(organisation=org, brand_name=org.name, website="example.com",
                                          industry="Dermatology")
            Order.objects.create(organisation=org, product=Order.Product.SEARCH_AUDIT, email=f"o{n}@example.com",
                                 currency="USD", amount=7999)
            sub = Subscription.objects.create(organisation=org, plan_key="starter", period="monthly",
                                              currency="USD", amount=1499, razorpay_plan=plan,
                                              status=Subscription.Status.ACTIVE)
            SubscriptionCharge.objects.create(subscription=sub, razorpay_payment_id=f"pay_RLSTEST00000{n}",
                                              amount=1499, currency="USD")
            AiSpend.objects.create(purpose="test", organisation=org, model="claude-haiku-5-5", cost_microusd=n)
        Order.objects.create(email="anon@example.com", currency="USD", amount=650)   # no organisation

    def tearDown(self):
        rls.restore({rls.BYPASS: "on", rls.ORG_IDS: "", rls.USER_ID: ""})   # back to the test default

    # -------------------------------------------------------------- the database setup itself
    def test_database_role_obeys_row_level_security(self):
        with connection.cursor() as cursor:
            cursor.execute("SELECT current_user, rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user")
            name, superuser, bypass = cursor.fetchone()
        self.assertFalse(superuser or bypass,
                         f"Tests run as {name}, which skips row-level security. Use a role without SUPERUSER "
                         "or BYPASSRLS (docs/16-security.md, 'Running the tests').")

    def test_every_table_with_organisation_data_has_a_forced_policy(self):
        tables = {m._meta.db_table: m._meta.label_lower for m in apps.get_models()
                  if _org_owned(m) and m._meta.label_lower not in NOT_TENANT_DATA}
        self.assertIn("billing_subscriptioncharge", tables)
        with connection.cursor() as cursor:
            cursor.execute("SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity, "
                           "EXISTS (SELECT 1 FROM pg_policies p WHERE p.tablename = c.relname "
                           "AND p.policyname = 'tenant_isolation') "
                           "FROM pg_class c WHERE c.relname = ANY(%s)", [list(tables)])
            found = {row[0]: row[1:] for row in cursor.fetchall()}
        for table, label in tables.items():
            self.assertEqual(found.get(table), (True, True, True),
                             f"{label} holds organisation data but has no forced row-level security policy: "
                             "add enable_sql() for it in a migration (accounts/rls.py)")

    # -------------------------------------------------------------- what a signed-in customer sees
    def test_a_query_that_forgets_to_filter_still_sees_only_your_organisation(self):
        rls.set_user_context(self.alice)
        self.assertEqual(list(Organisation.objects.values_list("name", flat=True)), ["Clinic A"])
        self.assertEqual(set(Membership.objects.values_list("user__email", flat=True)), {"alice@a.example"})
        for model in (ServiceProfile, Order, Subscription, AiSpend):
            self.assertEqual(set(model.objects.values_list("organisation_id", flat=True)), {self.org_a.pk},
                             model.__name__)
        self.assertEqual(list(SubscriptionCharge.objects.values_list("razorpay_payment_id", flat=True)),
                         ["pay_RLSTEST000001"])

    def test_visitors_and_users_without_an_organisation_see_nothing(self):
        loner = User.objects.create_user("loner@example.com", "pw-loner-123456")
        for user in (AnonymousUser(), loner):
            rls.set_user_context(user)
            for model in (Organisation, Membership, ServiceProfile, Order, Subscription, SubscriptionCharge, AiSpend):
                self.assertFalse(model.objects.exists(), f"{model.__name__} visible to {user}")

    def test_a_fresh_connection_with_nothing_set_sees_nothing(self):
        rls.clear_context()
        self.assertFalse(Organisation.objects.exists())
        self.assertFalse(Order.objects.exists())

    def test_writing_another_organisations_data_is_refused(self):
        rls.set_user_context(self.alice)
        attempts = [
            lambda: Order.objects.create(organisation=self.org_b, email="x@example.com", currency="USD", amount=1),
            lambda: Membership.objects.create(user=self.alice, organisation=self.org_b),   # join someone else's
            lambda: Organisation.objects.create(name="Not yours"),
            lambda: Order.objects.create(email="x@example.com", currency="USD", amount=1),  # no organisation
        ]
        for attempt in attempts:
            with self.assertRaises(DatabaseError), transaction.atomic():
                attempt()
        # Updates and deletes simply don't reach the other organisation's rows.
        self.assertEqual(ServiceProfile.objects.filter(organisation=self.org_b).update(industry="Hacked"), 0)
        self.assertEqual(Order.objects.filter(organisation=self.org_b).delete()[0], 0)
        rls.restore({rls.BYPASS: "on", rls.ORG_IDS: "", rls.USER_ID: ""})
        self.assertEqual(ServiceProfile.objects.get(organisation=self.org_b).industry, "Dermatology")

    def test_your_own_writes_work(self):
        rls.set_user_context(self.alice)
        Order.objects.create(organisation=self.org_a, email="a@example.com", currency="USD", amount=7999)
        self.assertEqual(ServiceProfile.objects.filter(organisation=self.org_a).update(industry="Dental"), 1)

    # -------------------------------------------------------------- reviewed exceptions
    def test_system_access_sees_everything_then_restores_the_context(self):
        rls.set_user_context(self.alice)
        with rls.system_access("test"):
            self.assertEqual(Organisation.objects.count(), 2)
            self.assertEqual(Order.objects.count(), 3)
        self.assertEqual(Organisation.objects.count(), 1)
        with self.assertRaises(RuntimeError), rls.system_access("test"):
            raise RuntimeError
        self.assertEqual(Organisation.objects.count(), 1, "context must come back after an error too")
        with self.assertRaises(ValueError):
            with rls.system_access(""):
                pass

    def test_system_access_is_used_only_in_reviewed_places(self):
        pattern = re.compile(r"""system_access(?:_view)?\(\s*(?:"([^"]+)"|'([^']+)')""")
        found = set()
        for path in ROOT.glob("*/**/*.py"):
            rel = path.relative_to(ROOT).as_posix()
            if rel.startswith((".venv/", "app/")) or "/tests/" in rel or "/migrations/" in rel or rel == "accounts/rls.py":
                continue
            text = path.read_text(encoding="utf-8")
            for double, single in pattern.findall(text):
                found.add((rel, double or single))
            for name in ("system_access(", "system_access_view("):
                calls = text.count(name) - text.count("def " + name)
                with_reason = len(re.findall(re.escape(name) + r"\s*\n?\s*[\"']", text))
                self.assertEqual(calls, with_reason, f"{rel}: every {name} needs a literal reason")
        self.assertEqual(found, ALLOWED_SYSTEM_ACCESS)

    # -------------------------------------------------------------- the middleware
    def test_middleware_limits_each_request_and_restores_afterwards(self):
        seen = {}

        def view(request):
            seen["names"] = list(Organisation.objects.values_list("name", flat=True))
            return HttpResponse("ok")

        request = RequestFactory().get("/app/")
        request.user = self.bob
        rls.RowLevelSecurityMiddleware(view)(request)
        self.assertEqual(seen["names"], ["Clinic B"])
        self.assertEqual(rls.current()[rls.BYPASS], "on", "the connection's previous context comes back")

        request.user = AnonymousUser()
        rls.RowLevelSecurityMiddleware(view)(request)
        self.assertEqual(seen["names"], [])

    def test_signed_in_pages_run_under_the_policies(self):
        from allauth.account.models import EmailAddress
        EmailAddress.objects.create(user=self.alice, email=self.alice.email, primary=True, verified=True)
        self.client.force_login(self.alice)
        page = self.client.get("/account/billing/", secure=True).content.decode()
        self.assertNotIn("Clinic B", page)
