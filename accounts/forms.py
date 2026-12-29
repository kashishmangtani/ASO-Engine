"""allauth's forms with our limits (rule 5) and the organisation step at sign-up (rule 8).

Every form allauth can show is listed in settings ACCOUNT_FORMS / MFA_FORMS and comes from here,
so every text field gets a max length. Turnstile and the honeypot are checked before these forms
run (accounts/views.py, rule 11).
"""
from allauth.account import forms as account_forms
from allauth.mfa.base import forms as mfa_base_forms
from allauth.mfa.recovery_codes import forms as mfa_recovery_forms
from allauth.mfa.totp import forms as mfa_totp_forms
from django import forms
from django.core.validators import MaxLengthValidator
from django.db import transaction

from .models import Membership, Organisation
from .rls import system_access

FIELD_LIMIT = 256  # long enough for any password manager, short enough to stop abuse


class LengthLimited:
    """Give every text field without a max length one, enforced on the server and in the browser."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            if isinstance(field, forms.CharField) and field.max_length is None:
                field.max_length = FIELD_LIMIT
                field.validators.append(MaxLengthValidator(FIELD_LIMIT))
                field.widget.attrs.setdefault("maxlength", str(FIELD_LIMIT))


class SignupForm(LengthLimited, account_forms.SignupForm):
    organisation = forms.CharField(max_length=120, label="Company name",
                                   widget=forms.TextInput(attrs={"autocomplete": "organization",
                                                                 "placeholder": "Your company"}))
    terms = forms.BooleanField(required=True)

    field_order = ["organisation", "email", "password1", "terms"]

    def clean_organisation(self):
        name = " ".join(self.cleaned_data["organisation"].split())
        if not name:
            raise forms.ValidationError("Please enter your company name.")
        return name

    def save(self, request):
        # The user, their organisation and their owner membership are created together or not at all.
        with transaction.atomic():
            user = super().save(request)
            # The new organisation isn't one of the visitor's yet, so row-level security would refuse it.
            with system_access("sign-up: create the new organisation and its owner"):
                organisation = Organisation.objects.create(name=self.cleaned_data["organisation"])
                Membership.objects.create(user=user, organisation=organisation, role=Membership.Role.OWNER)
        from core import funnel
        funnel.record("signup")
        return user


class LoginForm(LengthLimited, account_forms.LoginForm):
    pass


class RequestLoginCodeForm(LengthLimited, account_forms.RequestLoginCodeForm):
    pass


class ConfirmLoginCodeForm(LengthLimited, account_forms.ConfirmLoginCodeForm):
    pass


class ConfirmEmailVerificationCodeForm(LengthLimited, account_forms.ConfirmEmailVerificationCodeForm):
    pass


class ResetPasswordForm(LengthLimited, account_forms.ResetPasswordForm):
    pass


class ConfirmPasswordResetCodeForm(LengthLimited, account_forms.ConfirmPasswordResetCodeForm):
    pass


class ResetPasswordKeyForm(LengthLimited, account_forms.ResetPasswordKeyForm):
    pass


class ChangePasswordForm(LengthLimited, account_forms.ChangePasswordForm):
    pass


class SetPasswordForm(LengthLimited, account_forms.SetPasswordForm):
    pass


class AddEmailForm(LengthLimited, account_forms.AddEmailForm):
    pass


class ChangeEmailForm(LengthLimited, account_forms.ChangeEmailForm):
    pass


class ReauthenticateForm(LengthLimited, account_forms.ReauthenticateForm):
    pass


class ConfirmReauthenticationCodeForm(LengthLimited, account_forms.ConfirmReauthenticationCodeForm):
    pass


class UserTokenForm(LengthLimited, account_forms.UserTokenForm):
    pass


class MFAAuthenticateForm(LengthLimited, mfa_base_forms.AuthenticateForm):
    pass


class MFAReauthenticateForm(LengthLimited, mfa_base_forms.ReauthenticateForm):
    pass


class ActivateTOTPForm(LengthLimited, mfa_totp_forms.ActivateTOTPForm):
    pass


class DeactivateTOTPForm(LengthLimited, mfa_totp_forms.DeactivateTOTPForm):
    pass


class GenerateRecoveryCodesForm(LengthLimited, mfa_recovery_forms.GenerateRecoveryCodesForm):
    pass
