"""The free discovery call: the public page, the signed Cal.com webhook and the staff calls page."""
import hashlib
import hmac
import json
import time
from datetime import timedelta
from unittest import mock

from allauth.mfa.models import Authenticator
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone

from accounts import personal_data
from accounts.signals import AUTH_AT
from core.models import AuditLog, DiscoveryCall, FunnelEvent, WebhookEvent

SECRET = "test-cal-webhook-secret"  # gitleaks:allow (made-up test secret)
BOOKING = "https://cal.com/example/discovery-call"


def booking(trigger="BOOKING_CREATED", uid="bk_1", start=None, **extra):
    start = start or (timezone.now() + timedelta(days=2)).replace(microsecond=0)
    payload = {
        "uid": uid, "startTime": start.isoformat().replace("+00:00", "Z"),
        "attendees": [{"name": "Asha Rao", "email": "asha@clinic.example"}],
        "responses": {"name": {"value": "Asha Rao"}, "email": {"value": "asha@clinic.example"},
                      "website": {"value": "clinic.example"}, "business-type": {"value": "Dental clinic"},
                      "goals": {"value": "Show up when people ask ChatGPT for a dentist"}},
        **extra,
    }
    return {"triggerEvent": trigger, "createdAt": timezone.now().isoformat(), "payload": payload}


@override_settings(CAL_WEBHOOK_SECRET=SECRET)
class CalWebhookTests(TestCase):
    def setUp(self):
        cache.clear()

    def post(self, data, secret=SECRET, raw=None):
        body = raw if raw is not None else json.dumps(data).encode()
        signature = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest() if secret else ""
        return self.client.post("/webhooks/cal", body, content_type="application/json", secure=True,
                                HTTP_X_CAL_SIGNATURE_256=signature)

    def test_a_signed_booking_is_saved_counted_and_announced(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.post(booking()).status_code, 200)
        call = DiscoveryCall.objects.get()
        self.assertEqual((call.name, call.email, call.website, call.business_type, call.status),
                         ("Asha Rao", "asha@clinic.example", "https://clinic.example", "Dental clinic", "booked"))
        self.assertEqual(list(FunnelEvent.objects.values_list("name", flat=True)), ["call_booked"])
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("/staff/calls/", mail.outbox[0].body)

    def test_bad_or_missing_signatures_are_refused(self):
        self.assertEqual(self.post(booking(), secret="wrong-secret").status_code, 400)
        self.assertEqual(self.post(booking(), secret="").status_code, 400)
        self.assertFalse(DiscoveryCall.objects.exists())

    @override_settings(CAL_WEBHOOK_SECRET="")
    def test_without_a_secret_everything_is_refused(self):
        self.assertEqual(self.post(booking(), secret="").status_code, 400)
        self.assertEqual(self.post(booking(), secret="anything").status_code, 400)
        self.assertFalse(DiscoveryCall.objects.exists())

    def test_a_retried_delivery_changes_nothing(self):
        self.post(booking())
        self.assertEqual(self.post(booking()).content, b"duplicate")
        self.assertEqual(DiscoveryCall.objects.count(), 1)
        self.assertEqual(FunnelEvent.objects.count(), 1)
        self.assertEqual(WebhookEvent.objects.filter(provider="cal").count(), 1)

    def test_reschedule_moves_the_call_and_keeps_the_scan(self):
        self.post(booking())
        DiscoveryCall.objects.update(scan_score=61, scan_data={"checks": []}, scanned_at=timezone.now())
        later = (timezone.now() + timedelta(days=5)).replace(microsecond=0)
        self.post(booking("BOOKING_RESCHEDULED", uid="bk_2", start=later, rescheduleUid="bk_1"))
        old, new = DiscoveryCall.objects.get(booking_uid="bk_1"), DiscoveryCall.objects.get(booking_uid="bk_2")
        self.assertEqual((old.status, new.status, new.scan_score, new.start_at), ("rescheduled", "booked", 61, later))
        self.assertEqual(FunnelEvent.objects.count(), 1)       # a moved call is not a new booking

    def test_cancellation_marks_the_call(self):
        self.post(booking())
        self.post(booking("BOOKING_CANCELLED"))
        self.assertEqual(DiscoveryCall.objects.get().status, "cancelled")

    def test_unreadable_bookings_are_refused_and_nothing_is_kept(self):
        self.assertEqual(self.post(None, raw=b"not json").status_code, 400)
        bad_email = booking()
        bad_email["payload"]["responses"]["email"] = {"value": "not-an-email"}
        bad_email["payload"]["attendees"] = [{}]
        self.assertEqual(self.post(bad_email).status_code, 400)
        bad_uid = booking(uid="../../etc")
        self.assertEqual(self.post(bad_uid).status_code, 400)
        self.assertFalse(DiscoveryCall.objects.exists())
        self.assertFalse(WebhookEvent.objects.exists())        # a refused delivery can be retried

    def test_answers_are_capped_and_an_unsafe_website_is_dropped(self):
        data = booking()
        data["payload"]["responses"]["goals"] = {"value": "x" * 5000}
        data["payload"]["responses"]["website"] = {"value": "javascript:alert(1)"}
        self.post(data)
        call = DiscoveryCall.objects.get()
        self.assertEqual((len(call.notes), call.website), (2000, ""))

    def test_oversized_bodies_are_refused(self):
        self.assertEqual(self.post(None, raw=b"{" + b" " * (64 * 1024 + 1) + b"}").status_code, 413)

    def test_other_cal_events_change_nothing(self):
        self.assertEqual(self.post(booking("MEETING_ENDED")).content, b"ignored")
        self.assertFalse(DiscoveryCall.objects.exists())
        self.assertFalse(WebhookEvent.objects.exists())

    def test_only_post_is_allowed(self):
        self.assertEqual(self.client.get("/webhooks/cal", secure=True).status_code, 405)


class CallPageTests(TestCase):
    @override_settings(CAL_BOOKING_URL=BOOKING)
    def test_page_links_to_the_booking_page(self):
        response = self.client.get("/call/", secure=True)
        self.assertContains(response, f'href="{BOOKING}"')
        self.assertContains(response, 'rel="noopener noreferrer"')
        self.assertNotContains(response, "<form")              # booking happens on Cal.com: no form to protect

    @override_settings(CAL_BOOKING_URL="")
    def test_without_a_booking_link_it_points_to_contact(self):
        response = self.client.get("/call/", secure=True)
        self.assertContains(response, 'href="/contact"')
        self.assertNotContains(response, "cal.com")

    def test_entry_points_link_to_the_call_page(self):
        self.assertContains(self.client.get("/", secure=True), 'href="/call/"')

    def test_booking_link_must_be_a_cal_com_https_link(self):
        import os
        import subprocess
        import sys
        for bad in ("http://cal.com/x", "https://evil.example/x", "https://cal.com/x/y/z", "javascript:alert(1)"):
            env = {**os.environ, "DJANGO_SETTINGS_MODULE": "topnotch.settings_test", "CAL_BOOKING_URL": bad}
            done = subprocess.run([sys.executable, "-c", "import django; django.setup()"], env=env,
                                  capture_output=True, text=True, timeout=60)
            self.assertNotEqual(done.returncode, 0, bad)
            self.assertIn("CAL_BOOKING_URL", done.stderr)


class StaffCallsTests(TestCase):
    def setUp(self):
        cache.clear()
        self.call = DiscoveryCall.objects.create(
            booking_uid="bk_1", start_at=timezone.now() - timedelta(hours=1), name="Asha Rao",
            email="asha@clinic.example", website="https://clinic.example", business_type="Dental clinic")

    def sign_in(self, staff: bool):
        user = get_user_model().objects.create_user("s@example.com", "pw-calls-123456789",
                                                    is_staff=staff)  # gitleaks:allow (made-up test password)
        Authenticator.objects.create(user=user, type=Authenticator.Type.TOTP, data={"secret": "x"})
        self.client.force_login(user)
        session = self.client.session
        session[AUTH_AT] = int(time.time())
        session.save()
        return user

    def test_staff_see_calls_and_each_view_is_logged(self):
        user = self.sign_in(staff=True)
        response = self.client.get("/staff/calls/", secure=True)
        self.assertContains(response, "Asha Rao")
        self.assertEqual(response["X-Robots-Tag"], "noindex, nofollow")
        self.assertEqual(response["Cache-Control"], "no-store")
        self.assertTrue(AuditLog.objects.filter(action="staff_viewed_calls", actor=user).exists())

    def test_customers_get_404_everywhere(self):
        self.sign_in(staff=False)
        self.assertEqual(self.client.get("/staff/calls/", secure=True).status_code, 404)
        for path in ("/staff/calls/outcome", "/staff/calls/scan", "/staff/calls/follow-up"):
            response = self.client.post(path, {"call": self.call.pk, "outcome": "pro"}, secure=True)
            self.assertEqual(response.status_code, 404, path)
        self.call.refresh_from_db()
        self.assertEqual(self.call.outcome, "")

    def test_outcome_is_whitelisted_and_counts_a_held_call_once(self):
        self.sign_in(staff=True)
        self.assertEqual(self.client.post("/staff/calls/outcome", {"call": self.call.pk, "outcome": "boss"},
                                          secure=True).status_code, 404)
        self.assertEqual(self.client.post("/staff/calls/outcome", {"call": "1 OR 1=1", "outcome": "pro"},
                                          secure=True).status_code, 404)
        for outcome in ("pro", "starter"):
            self.client.post("/staff/calls/outcome", {"call": self.call.pk, "outcome": outcome}, secure=True)
        self.call.refresh_from_db()
        self.assertEqual(self.call.outcome, "starter")
        self.assertEqual(FunnelEvent.objects.filter(name="call_held").count(), 1)

    def test_follow_up_emails_the_matching_checkout_once(self):
        self.sign_in(staff=True)
        self.call.outcome = DiscoveryCall.Outcome.AUDIT
        self.call.save()
        for _ in range(2):
            self.client.post("/staff/calls/follow-up", {"call": self.call.pk}, secure=True)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["asha@clinic.example"])
        self.assertIn("/app/checkout/?plan=audit", mail.outbox[0].body)
        self.call.refresh_from_db()
        self.assertIsNotNone(self.call.follow_up_sent_at)

    def test_no_follow_up_without_a_recommendation(self):
        self.sign_in(staff=True)
        self.client.post("/staff/calls/follow-up", {"call": self.call.pk}, secure=True)
        self.assertEqual(len(mail.outbox), 0)

    def test_scan_runs_the_guarded_audit_in_the_background(self):
        self.sign_in(staff=True)
        result = {"score": 66, "checks": [{"category": "Content", "name": "Single clear H1", "passed": False,
                                           "detail": "ignored"}]}
        with mock.patch("core.auditor.audit", return_value=result) as audit:
            self.client.post("/staff/calls/scan", {"call": self.call.pk}, secure=True)
        audit.assert_called_once_with("https://clinic.example", public=True)
        self.call.refresh_from_db()
        self.assertEqual(self.call.scan_score, 66)
        self.assertEqual(self.call.scan_data["checks"][0], {"category": "Content", "name": "Single clear H1",
                                                            "passed": False})


class CallPersonalDataTests(TestCase):
    def test_calls_are_exported_deleted_and_purged(self):
        user = get_user_model().objects.create_user("asha@clinic.example", "pw-calls-123456789")  # gitleaks:allow
        DiscoveryCall.objects.create(booking_uid="bk_1", start_at=timezone.now(), email="asha@clinic.example",
                                     name="Asha Rao")
        exported = personal_data.export(user, [])
        self.assertEqual(exported["discovery_calls"][0]["name"], "Asha Rao")
        personal_data.close_account(user)
        self.assertFalse(DiscoveryCall.objects.exists())

        DiscoveryCall.objects.create(booking_uid="bk_old", start_at=timezone.now() - timedelta(days=400),
                                     email="old@example.com")
        DiscoveryCall.objects.create(booking_uid="bk_new", start_at=timezone.now(), email="new@example.com")
        call_command("purge_old_data", stdout=mock.MagicMock())
        self.assertEqual(list(DiscoveryCall.objects.values_list("booking_uid", flat=True)), ["bk_new"])
