"""A plan built by code from the audit results: what a correct answer looks like structurally.

Used by the CI tests to check the scorer (a correct plan must pass; each kind of mistake must be caught)
without calling Claude.
"""


def good_plan(audit_data: dict) -> dict:
    checks = audit_data["checks"]
    failed = [c for c in checks if not c["passed"]]
    priorities = [{
        "title": f"Fix: {c['name']}",
        "checks": [c["name"]],
        "why": "This affects whether AI assistants can find and trust the site.",
        "steps": ["Ask your web developer to make this change.", "Check the page again afterwards."],
        "impact": "high" if c["weight"] >= 8 else "medium",
        "effort": "quick",
    } for c in sorted(failed, key=lambda c: -c["weight"])]
    if not priorities:
        priorities = [{"title": "Keep the site this way", "checks": [], "why": "Everything passed.",
                       "steps": ["Re-run the check after big changes.", "Keep content dated."],
                       "impact": "low", "effort": "quick"}]
    return {
        "summary": f"The site scored {audit_data['score']}/100. Start with the highest-weighted fix below.",
        "explanations": [{"check": c["name"], "what_it_means": "What this check looks at.",
                          "why_it_matters": "Why it matters for AI answers."} for c in checks],
        "priorities": priorities,
    }
