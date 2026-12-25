"""Server-side validation for the public forms (rules 3 and 5). Every field has a max length."""
import re

from django import forms

EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,190}\.[^@\s]{2,63}$")
WEBSITE_RE = re.compile(r"^(https?://)?[a-z0-9.-]+\.[a-z]{2,63}(:\d{2,5})?(/[^\s<>\"']*)?$", re.I)


class _PublicForm(forms.Form):
    # Honeypot: hidden from people, bots fill it in (rule 11).
    company_url = forms.CharField(max_length=300, required=False)

    def clean_email(self):
        email = self.cleaned_data["email"].strip()
        if not EMAIL_RE.match(email):
            raise forms.ValidationError("invalid")
        return email


class CheckForm(_PublicForm):
    website = forms.CharField(max_length=300)
    email = forms.CharField(max_length=254)
    name = forms.CharField(max_length=200, required=False)

    def clean_website(self):
        website = self.cleaned_data["website"].strip()
        if not WEBSITE_RE.match(website):
            raise forms.ValidationError("invalid")
        return website


class ContactForm(_PublicForm):
    email = forms.CharField(max_length=254)
    name = forms.CharField(max_length=200, required=False)
    website = forms.CharField(max_length=300, required=False)
    message = forms.CharField(max_length=5000, required=False)
    plan = forms.CharField(max_length=60, required=False)


class AuditOrderForm(_PublicForm):
    """Paid one-off audit. The price is never a form field: the server sets it from `currency`."""

    website = forms.CharField(max_length=300)
    email = forms.CharField(max_length=254)
    currency = forms.ChoiceField(choices=[("USD", "USD"), ("INR", "INR")])   # whitelist (rule 3)
    terms = forms.BooleanField(required=True)

    def clean_website(self):
        website = self.cleaned_data["website"].strip()
        if not WEBSITE_RE.match(website):
            raise forms.ValidationError("invalid")
        return website


class ClientErrorForm(forms.Form):
    """A JavaScript error reported by our own pages (core/views_telemetry.py). Only these fields, all capped."""

    message = forms.CharField(max_length=300)
    source = forms.RegexField(regex=r"^/static/[A-Za-z0-9._/-]{1,150}$", max_length=160)
    line = forms.IntegerField(min_value=0, max_value=1_000_000, required=False)
    column = forms.IntegerField(min_value=0, max_value=1_000_000, required=False)
    page = forms.RegexField(regex=r"^/[A-Za-z0-9._~/-]{0,150}$", max_length=160)
