from allauth.mfa.models import Authenticator
from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase, override_settings

from accounts.adapters import MFAAdapter


class EncryptionTests(SimpleTestCase):
    def test_round_trip_and_never_plain_text(self):
        adapter = MFAAdapter()
        token = adapter.encrypt("JBSWY3DPEHPK3PXP")
        self.assertTrue(token.startswith("f1:"))
        self.assertNotIn("JBSWY3DPEHPK3PXP", token)
        self.assertEqual(adapter.decrypt(token), "JBSWY3DPEHPK3PXP")

    def test_old_key_still_decrypts_after_rotation(self):
        with override_settings(SECRET_KEY="old-key-" + "x" * 50):
            token = MFAAdapter().encrypt("secret")
        with override_settings(SECRET_KEY="new-key-" + "y" * 50, SECRET_KEY_FALLBACKS=["old-key-" + "x" * 50]):
            self.assertEqual(MFAAdapter().decrypt(token), "secret")
        with override_settings(SECRET_KEY="new-key-" + "y" * 50, SECRET_KEY_FALLBACKS=[]), self.assertRaises(ValueError):
            MFAAdapter().decrypt(token)

    def test_unencrypted_values_are_refused(self):
        with self.assertRaises(ValueError):
            MFAAdapter().decrypt("JBSWY3DPEHPK3PXP")


class StaffDeleteTests(TestCase):
    def test_only_customers_may_remove_an_authenticator(self):
        User = get_user_model()
        staff = User.objects.create_user("s@example.com", "pw-staff-123456", is_staff=True)
        customer = User.objects.create_user("c@example.com", "pw-cust-1234567")
        adapter = MFAAdapter()
        self.assertFalse(adapter.can_delete_authenticator(Authenticator(user=staff, type="totp", data={})))
        self.assertTrue(adapter.can_delete_authenticator(Authenticator(user=customer, type="totp", data={})))
