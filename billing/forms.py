"""Checkout and setup forms (rules 3, 5): whitelisted choices, a max length on every text field."""
import re

from django import forms

from accounts.models import ServiceProfile
from core import pricing
from core.forms import WEBSITE_RE

AUDIT = "audit"
PLAN_CHOICES = [(k, k) for k in pricing.CHECKOUT_PLANS] + [(AUDIT, AUDIT)]
PERIOD_CHOICES = [(p["key"], p["key"]) for p in pricing.PERIODS]
CURRENCY_CHOICES = [(c, c) for c in pricing.CURRENCIES]
NAME_RE = re.compile(r"^[^<>{}\n\r]{1,120}$")


class CheckoutForm(forms.Form):
    """What to buy. Never an amount: the server prices it from these whitelisted values."""

    plan = forms.ChoiceField(choices=PLAN_CHOICES)
    period = forms.ChoiceField(choices=PERIOD_CHOICES, required=False)
    currency = forms.ChoiceField(choices=CURRENCY_CHOICES)
    terms = forms.BooleanField(required=True)

    def clean(self):
        data = super().clean()
        if data.get("plan") and data["plan"] != AUDIT and not data.get("period"):
            raise forms.ValidationError("period")
        return data


class SetupForm(forms.ModelForm):
    class Meta:
        model = ServiceProfile
        fields = ["brand_name", "other_names", "website", "industry", "competitors", "locations"]
        labels = {
            "brand_name": "Business name",
            "other_names": "Other names customers use (optional)",
            "website": "Website",
            "industry": "What you do",
            "competitors": "Main competitors, one per line (optional)",
            "locations": "Where you serve customers (optional)",
        }
        widgets = {"competitors": forms.Textarea(attrs={"rows": 4})}

    def clean_brand_name(self):
        value = " ".join(self.cleaned_data["brand_name"].split())
        if not NAME_RE.match(value):
            raise forms.ValidationError("Use letters, numbers and ordinary punctuation.")
        return value

    def clean_industry(self):
        return " ".join(self.cleaned_data["industry"].split())

    def clean_website(self):
        website = self.cleaned_data["website"].strip()
        if not WEBSITE_RE.match(website):
            raise forms.ValidationError("Enter a website address such as yourbusiness.com.")
        return website

    def clean_competitors(self):
        lines = [" ".join(c.split())[:120] for c in self.cleaned_data["competitors"].splitlines() if c.strip()]
        if len(lines) > 10:
            raise forms.ValidationError("List up to 10 competitors.")
        return "\n".join(lines)
