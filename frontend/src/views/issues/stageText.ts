import type { TFunction } from "i18next";

import type { IssueStage } from "../../api/types";
import type { StageStepperState } from "../../design-system/components/navigation";
import { limitLabel } from "../projects/runActivityState";

/** The issue's stages (JSW-57) as the strip shows them: pure, so a unit test reads them without rendering. */

const NOTE_MAX = 160;

/** A record's own words, clipped for the strip (its full text is the title). */
export const clip = (text: string) => (text.length > NOTE_MAX ? `${text.slice(0, NOTE_MAX - 1)}…` : text);

/** The issue view's tab where a stage's work is shown in full: its run's role's, else the stage's own. */
export function tabOf(stage: IssueStage): string {
  const role = stage.run?.role;
  if (role === "plan") return "assigner";
  if (role === "build" || role === "resolve") return "executor";
  if (role === "qa") return "qa";
  if (role !== undefined) return "reviewer";
  // No run yet: the tab where the stage's first one starts.
  const own: Partial<Record<IssueStage["id"], string>> = {
    planned: "assigner", approved: "description", executor: "executor", qa: "qa", reviewer: "reviewer", done: "",
  };
  return own[stage.id] ?? "landing";
}

/** How a stage draws: done (a warning when there is something to look at), the now stage running, waiting on the user
 * or failed, still to come, skipped, unknown. */
export function visualState(stage: IssueStage): StageStepperState {
  if (stage.state === "done") return stage.tone === "warning" ? "warning" : "done";
  if (stage.state === "now") {
    if (stage.tone === "failed") return "failed";
    // A run that stopped, with nothing to press: its worktree is gone. While its process still ends, it is under way.
    if (stage.action === "" && stage.stopped != null && stage.run?.finished != null) return "warning";
    if (stage.action === "" || (stage.doing !== "" && stage.action !== "answer" && stage.action !== "station")) return "running";
    return "warning";
  }
  if (stage.state === "next") return "waiting";
  return stage.state;
}

/** What the now stage asks of the user, in words that name the thing ("" when it asks nothing). */
export function actionText(stage: IssueStage, t: TFunction): string {
  switch (stage.action) {
    case "": return "";
    case "answer": return t("issue.stages.action.answer", { ask: stage.ask ?? "" });
    case "station": return t("issue.stages.action.station", { station: stage.station ?? "" });
    case "start": return t(`issue.stages.action.start.${stage.id}`, { defaultValue: t("issue.stages.action.start.executor") });
    case "merge":
      return stage.prs.length === 0
        ? t("issue.stages.action.mergeAny")
        : t("issue.stages.action.merge", { prs: stage.prs.map((p) => `#${p.number}`).join(", ") });
    default: return t(`issue.stages.action.${stage.action}`);
  }
}

/** What stopped the now stage's run, which is no failure (JSW-177): the usage limit and when it resets, or who cancelled it. */
export function stoppedText(stopped: NonNullable<IssueStage["stopped"]>, when: (at: string) => string, t: TFunction): string {
  if (stopped.why === "limit") return limitLabel({ limit: { window: "", resets_at: stopped.resets_at } }, when, t);
  return stopped.by !== "" ? t("setup.runs.goOn.stoppedBy", { name: stopped.by }) : t("setup.runs.goOn.stopped");
}

/** Why a stage is skipped or unknown, or how a done one was done ("" when nothing is to say). */
export function reasonText(stage: IssueStage, t: TFunction): string {
  if (stage.reason === "") return "";
  if (stage.reason === "qa_no_browser") {
    return stage.note !== "" ? t("issue.stages.reason.qa_no_browser", { station: stage.note }) : t("issue.stages.reason.qa_no_browserHere");
  }
  return t(`issue.stages.reason.${stage.reason}`);
}

