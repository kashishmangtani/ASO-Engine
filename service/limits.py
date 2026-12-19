"""What each organisation's plan allows. The numbers come from core.pricing.PLAN_CONTENTS, the same
source the pricing page is written from, so what we sell and what we run can never differ."""
from billing.models import live_subscription
from core.pricing import PLAN_CONTENTS

from .models import Fact, TrackedQuestion

FACTS_PER_CHECK = 12   # fact-sheet lines checked in one fact-check run (keeps one run's cost bounded)


class LimitError(Exception):
    """A request goes over what the plan allows. The message is safe to show to the customer."""


def plan_key(organisation, allow_lapsed: bool = False) -> str | None:
    """The live plan; with allow_lapsed (staff test runs only), the most recent plan held."""
    sub = live_subscription(organisation)
    if sub is None and allow_lapsed:
        sub = organisation.subscriptions.order_by("-created_at").first()
    return sub.plan_key if sub and sub.plan_key in PLAN_CONTENTS else None


def allowance(organisation, item: str, allow_lapsed: bool = False) -> int:
    key = plan_key(organisation, allow_lapsed)
    if key is None:
        raise LimitError("This organisation has no live plan.")
    return PLAN_CONTENTS[key][item]


def add_questions(organisation, texts: list[str]) -> list[TrackedQuestion]:
    texts = [t.strip() for t in texts if t and t.strip()]
    if any(len(t) > 300 for t in texts):
        raise LimitError("Each question must be 300 characters or fewer.")
    limit = allowance(organisation, "questions_per_week")
    active = organisation.tracked_questions.filter(active=True).count()
    if active + len(texts) > limit:
        raise LimitError(f"Your plan tracks up to {limit} questions; {active} are already active.")
    return TrackedQuestion.objects.bulk_create(TrackedQuestion(organisation=organisation, text=t) for t in texts)


def add_fact(organisation, question: str, answer: str, approved: bool = False) -> Fact:
    question, answer = question.strip(), answer.strip()
    if not question or not answer or len(question) > 500 or len(answer) > 2000:
        raise LimitError("A fact needs a question (up to 500 characters) and an answer (up to 2,000).")
    if organisation.facts.count() >= FACTS_PER_CHECK:
        raise LimitError(f"The fact sheet holds up to {FACTS_PER_CHECK} facts.")
    return Fact.objects.create(organisation=organisation, question=question, answer=answer, approved=approved)
