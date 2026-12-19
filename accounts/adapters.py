"""allauth MFA adapter: authenticator secrets encrypted at rest, and staff can't turn 2FA off."""
import base64
import hashlib

from allauth.mfa.adapter import DefaultMFAAdapter
from allauth.mfa.models import Authenticator
from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from django.conf import settings

PREFIX = "f1:"  # marks encrypted values


def _fernet() -> MultiFernet:
    # Keys come from DJANGO_SECRET_KEY (and SECRET_KEY_FALLBACKS while rotating it), so a copy of
    # the database alone doesn't reveal anyone's authenticator secret.
    keys = [settings.SECRET_KEY, *getattr(settings, "SECRET_KEY_FALLBACKS", [])]
    return MultiFernet([
        Fernet(base64.urlsafe_b64encode(hashlib.sha256(f"topnotch-mfa:{k}".encode()).digest())) for k in keys
    ])


class MFAAdapter(DefaultMFAAdapter):
    def encrypt(self, text: str) -> str:
        return PREFIX + _fernet().encrypt(text.encode()).decode()

    def decrypt(self, encrypted_text: str) -> str:
        if not encrypted_text.startswith(PREFIX):
            raise ValueError("authenticator secret is not encrypted")
        try:
            return _fernet().decrypt(encrypted_text[len(PREFIX):].encode()).decode()
        except InvalidToken:
            raise ValueError("authenticator secret can't be decrypted with the current keys") from None

    def can_delete_authenticator(self, authenticator: Authenticator) -> bool:
        # 2FA is required for staff (CLAUDE.md rule 2): they may replace it, never remove it.
        if authenticator.user.is_staff:
            return False
        return super().can_delete_authenticator(authenticator)
