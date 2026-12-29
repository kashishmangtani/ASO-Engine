"""Create the Razorpay plans the site sells (each plan x billing period x currency) at today's prices.

Safe to run again: a plan already created at the same amount is skipped. After a price or GST change,
run it again; new subscriptions use the new plans and existing ones keep theirs.
"""
from django.core.management.base import BaseCommand, CommandError

from billing import razorpay_subs
from billing.models import RazorpayPlan
from core import pricing


class Command(BaseCommand):
    help = "Create missing Razorpay plans for the self-checkout plans at current prices."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="List what would be created; call nothing.")

    def handle(self, *args, dry_run=False, **opts):
        created = skipped = 0
        for key in pricing.CHECKOUT_PLANS:
            name = pricing.PLANS_BY_KEY[key]["name"]
            for period in pricing.PERIOD_MONTHS:
                for currency in pricing.CURRENCIES:
                    amount = pricing.plan_cycle_price(key, period, currency)["total"]
                    if RazorpayPlan.objects.filter(plan_key=key, period=period, currency=currency, amount=amount).exists():
                        skipped += 1
                        continue
                    label = f"{name} ({period.replace('_', '-')}, {currency})"
                    if dry_run:
                        self.stdout.write(f"Would create {label}: {pricing.format_money(amount, currency)}")
                        created += 1
                        continue
                    try:
                        plan_id = razorpay_subs.create_plan(label, period, currency, amount)
                    except razorpay_subs.RazorpayError as e:
                        raise CommandError(f"{label}: {e}") from None
                    RazorpayPlan.objects.create(plan_key=key, period=period, currency=currency,
                                                amount=amount, razorpay_plan_id=plan_id)
                    self.stdout.write(f"Created {label}: {plan_id}")
                    created += 1
        verb = "would create" if dry_run else "created"
        self.stdout.write(self.style.SUCCESS(f"Done: {created} {verb}, {skipped} already there."))
