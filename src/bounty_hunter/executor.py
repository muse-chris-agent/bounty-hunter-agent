"""Build + submit executor — DAY 2 STUB.

Day 1 scope is fetch -> score -> pick -> plan. This module is the seam
where the Day 2 executor plugs in: it validates a plan and, today, REFUSES
to do any live work. Live execution (kit fetch, repo create, bundle,
submit) requires:
  * mode == "live" AND the explicit --live flag (passed in as live=True), and
  * at most 1 submission per run (enforced here, not in a prompt), and
  * $0 spend (any entry fee or payment aborts the run).

Nothing in this module sends a request, creates a repo, or spends money.
"""

from __future__ import annotations

MAX_SUBMISSIONS_PER_RUN = 1


class ExecutorRefused(Exception):
    """Raised when live work is requested without the required safeguards."""


def validate_plan(plan: dict) -> list[str]:
    """Check a plan is complete and safe. Returns a list of problems (empty = OK)."""
    problems = []
    for key in ("bounty_slug", "bounty_title", "steps"):
        if not plan.get(key):
            problems.append(f"plan is missing {key}")
    if not plan.get("steps"):
        problems.append("plan has no steps")
    return problems


def execute(plan: dict, live: bool = False, submissions_done: int = 0) -> dict:
    """Execute a plan. Day 1: always refuses live work.

    Day 2 will implement, in order: kit fetch -> repo create -> build ->
    local gate -> kit bundle -> submit (once). Each step will re-check the
    kill switch and the 1-submission cap before acting.
    """
    problems = validate_plan(plan)
    if problems:
        return {"status": "invalid_plan", "problems": problems}
    if not live:
        return {"status": "refused",
                "reason": "live execution is disabled: run with --live (Day 2 executor)"}
    if submissions_done >= MAX_SUBMISSIONS_PER_RUN:
        raise ExecutorRefused(
            f"submission cap reached: {submissions_done}/{MAX_SUBMISSIONS_PER_RUN} this run")
    # Day 2: the real executor lands here. Until then, refuse explicitly
    # rather than silently doing nothing.
    return {"status": "refused",
            "reason": "live executor not implemented yet (Day 2 work)"}
