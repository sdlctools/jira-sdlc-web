/** What a QA run's outcome reads as (JSW-51): its badge, shared by the QA panel and the issue view's QA line. */
import { QA_OUTCOMES, type QaOutcome } from "../../api/setup";
import type { StateBadgeState } from "../../design-system/components/feedback";

/** Passed is done, failed an error, incomplete a warning (some cases unchecked), not needed idle (nothing to check). */
export const QA_BADGE: Record<QaOutcome, StateBadgeState> = {
  qa_passed: "done", qa_failed: "failed", qa_incomplete: "waiting", qa_not_needed: "idle",
};

export const isQaOutcome = (outcome: string): outcome is QaOutcome => (QA_OUTCOMES as readonly string[]).includes(outcome);

/** The report's own file in the evidence folder: drawn as the report, not listed again among the logs. */
export const QA_REPORT = "report.md";
