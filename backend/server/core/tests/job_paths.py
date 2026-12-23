"""The ways through the web research machine (``machines/web-research``): what its agents answer and what the person does
(``core.tests.job_world``). Two researchers, one per question."""

from core.job_blocks import End
from core.tests.job_world import Path, finding

GAP = {"question": "What does it cost in 2026?", "why": "the sources are from 2024"}
GAPS = End({"gaps": [GAP]})
NO_ROUNDS = {"extraRounds": 0}
FAILED = End(error="the page didn't open")
NOTHING = End({"findings": []})
EDITED = [{"id": "q9", "text": "Who uses it?"}]
STATES = ("planning", "planReady", "searching", "checking", "writing", "reportReady")

PATHS = {
    "straight": Path(),
    "plan-changed": Path(people={("planReady", 1): {"chosen": "change", "note": "Leave out the paid tools"}}),
    "questions-edited": Path(people={("planReady", 1): {"chosen": "approve", "data": EDITED}}),
    "report-changed": Path(people={("reportReady", 1): {"chosen": "change", "note": "Shorter"}}),
    "gap-and-a-round": Path({("checking", 1, 0, 1): GAPS}),
    "gap-and-no-round": Path({("checking", 1, 0, 1): GAPS}, given=NO_ROUNDS),
    "one-researcher-failed": Path({("searching", 1, 1, 1): FAILED}, given=NO_ROUNDS),
    "nothing-found": Path({("searching", 1, 0, 1): NOTHING, ("searching", 1, 1, 1): FAILED}),
    "planner-failed": Path({("planning", 1, 0, 1): FAILED}),
    "checker-failed": Path({("checking", 1, 0, 1): FAILED}),
    "writer-failed": Path({("writing", 1, 0, 1): FAILED}),
    "wrong-shape-once": Path({("searching", 1, 0, 1): End({"findings": [{**finding("q1"), "url": "a page"}]})}),
    "wrong-shape-twice": Path({("planning", 1, 0, 1): End({"questions": []}), ("planning", 1, 0, 2): End("prose")}),
    "no-answer-at-all": Path({("writing", 1, 0, 1): End(), ("writing", 1, 0, 2): End()}),
    **{f"cancelled-{state}": Path(cancel=(state, 1)) for state in STATES},
    "cancelled-needsYou": Path({("planning", 1, 0, 1): FAILED}, cancel=("needsYou", 1)),
}
