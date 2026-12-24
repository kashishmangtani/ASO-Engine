"""Daily caps and a kill switch for paid AI calls (go-live hardening).

Every call to a paid AI model goes through `ai_call()`:

    with ai_budget.ai_call("paid_audit_report", model, organisation=org,
                           max_output_tokens=llm.STRUCTURED_MAX_TOKENS, prompt_chars=len(prompt)) as usage:
        result = llm.structured(..., on_usage=usage.record)

Before the call it reserves the call's highest possible cost and refuses (BudgetExceeded) when:
- AI_KILL_SWITCH is on (stops every AI call at once),
- the model has no price in AI_MODEL_PRICES (an unpriced model would make the caps meaningless),
- today's spend (UTC day, settled plus reserved) would pass AI_DAILY_BUDGET_USD, or for one
  organisation AI_DAILY_BUDGET_PER_ORG_USD.
After the call the reservation is replaced by the real cost from the token counts. Every refusal is
logged as an error, which emails the alert addresses (topnotch.alerts).
"""
import logging
from contextlib import contextmanager
from datetime import datetime, time, timezone

from django.conf import settings
from django.db import connection, transaction
from django.db.models import Sum

from accounts.rls import system_access

from .models import AiSpend

log = logging.getLogger("topnotch.ai_budget")

CHARS_PER_TOKEN = 3          # conservative: real English text averages about 4 characters a token
INPUT_ALLOWANCE = 1000       # system prompt, schema and request overhead
ADVISORY_LOCK_KEY = 7342001  # serialises budget checks so two calls can't both squeeze under the cap


class BudgetExceeded(Exception):
    """The call was refused. `code`: kill_switch, unpriced_model, daily_budget or org_daily_budget."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def cost_microusd(model: str, input_tokens: int, output_tokens: int) -> int:
    price_in, price_out = settings.AI_MODEL_PRICES[model]     # US dollars per million tokens
    return round(input_tokens * price_in + output_tokens * price_out)


def _start_of_today():
    return datetime.combine(datetime.now(timezone.utc).date(), time.min, tzinfo=timezone.utc)


def spent_today_microusd(organisation=None) -> int:
    with system_access("ai budget: totals across organisations"):
        rows = AiSpend.objects.filter(created_at__gte=_start_of_today())
        if organisation is not None:
            rows = rows.filter(organisation=organisation)
        return rows.aggregate(total=Sum("cost_microusd"))["total"] or 0


class Usage:
    def __init__(self):
        self.input_tokens = None
        self.output_tokens = None

    def record(self, input_tokens: int, output_tokens: int) -> None:
        self.input_tokens, self.output_tokens = int(input_tokens), int(output_tokens)


def _refuse(code: str, message: str, *args) -> None:
    log.error("AI call refused (%s): " + message, code, *args)
    raise BudgetExceeded(code)


@contextmanager
def ai_call(purpose: str, model: str, *, organisation=None, order=None, max_output_tokens: int, prompt_chars: int):
    if settings.AI_KILL_SWITCH:
        _refuse("kill_switch", "AI_KILL_SWITCH is on; %s was not run", purpose)
    if model not in settings.AI_MODEL_PRICES:
        _refuse("unpriced_model", "model %s has no price in AI_MODEL_PRICES", model)

    reserve = cost_microusd(model, prompt_chars // CHARS_PER_TOKEN + INPUT_ALLOWANCE, max_output_tokens)
    with system_access("ai budget: reserve a call"), transaction.atomic():
        if connection.vendor == "postgresql":
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_xact_lock(%s)", [ADVISORY_LOCK_KEY])
        cap = round(settings.AI_DAILY_BUDGET_USD * 1_000_000)
        if spent_today_microusd() + reserve > cap:
            _refuse("daily_budget", "today's AI spend would pass AI_DAILY_BUDGET_USD (%s USD)",
                    settings.AI_DAILY_BUDGET_USD)
        if organisation is not None:
            org_cap = round(settings.AI_DAILY_BUDGET_PER_ORG_USD * 1_000_000)
            if spent_today_microusd(organisation) + reserve > org_cap:
                _refuse("org_daily_budget", "organisation %s would pass AI_DAILY_BUDGET_PER_ORG_USD (%s USD)",
                        organisation.pk, settings.AI_DAILY_BUDGET_PER_ORG_USD)
        record = AiSpend.objects.create(purpose=purpose[:40], organisation=organisation, order=order, model=model,
                                        cost_microusd=reserve)

    usage = Usage()
    try:
        yield usage
    finally:
        with system_access("ai budget: settle a call"):
            if usage.input_tokens is None:
                # No response arrived (network or API error): the provider bills nothing.
                record.cost_microusd = 0
            else:
                record.input_tokens, record.output_tokens = usage.input_tokens, usage.output_tokens
                record.cost_microusd = cost_microusd(model, usage.input_tokens, usage.output_tokens)
            record.settled = True
            record.save(update_fields=["input_tokens", "output_tokens", "cost_microusd", "settled"])
