import { useTranslation } from "react-i18next";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";

import { getInstanceRuns, requestExecutorRun } from "../../api/setup";
import type { SetupRun } from "../../api/setup";
import type { Instance } from "../../api/types";
import { StateBadge } from "../../design-system/components/feedback";
import QaEvidence from "./QaEvidence";
import { isQaOutcome, QA_BADGE } from "./qaState";
import SkillRunPanel from "./SkillRunPanel";
import { isLive } from "./useSetupRun";

type Props = {
  slug: string;
  issueKey: string;
  /**
   * Where a run starts: the issue's instance (its worktree). `null` = none (never planned with a worktree, or wiped):
   * the run is shown read only, with no run, follow-up, stop or answer offered (the server needs the worktree for each).
   */
  instance: (Pick<Instance, "id" | "n" | "state"> & { read_only?: string }) | null;
  /** The run shown: the instance's latest (the Instances tab), or the issue's by key (the issue view). */
  latest: SetupRun | null;
  staff: boolean;
  /** An earlier run on the issue view: shown, not acted on. */
  readOnly?: boolean;
  /** `false` inside the issue view's run row (`SkillRunPanel`). */
  heading?: boolean;
  onChanged: () => void;
  headingLevel?: "h3" | "h4";
  testId: string;
};

/**
 * **QA, run in an issue's worktree** (JSW-51): `/jira-sdlc:jira-task-qa` with Claude in Chrome, between the executor
 * and the reviewer. It follows the QA plan the executor named against the worktree's running instance, keeps its
 * evidence in the run's `qa/` folder and ends on its marker (`QA PASSED 3/3`, `QA FAILED 1/3: …`, `QA INCOMPLETE 2/3:
 * …`, `QA NOT NEEDED: …`), shown as its outcome; a finished run's evidence is shown under it. The executor's end
 * queues it on its own where the project's QA is on; staff run it by hand here (the server refuses it on a station
 * that doesn't run QA, and says so).
 */
export default function QaRunPanel({ slug, issueKey, instance, latest, staff, readOnly = false, heading, onChanged, headingLevel = "h4", testId }: Props) {
  const { t } = useTranslation();
  return (
    <SkillRunPanel
      slug={slug}
      initial={latest}
      source={{
        start: (note, profile) =>
          instance === null ? Promise.reject(new Error("no instance")) : requestExecutorRun(slug, instance.id, note, "qa", profile),
        latest: () => (instance === null ? Promise.resolve(latest) : getInstanceRuns(slug, instance.id, "qa").then((runs) => runs.latest)),
      }}
      texts={{
        title: t("instances.qa.title"),
        intro: t("instances.qa.intro"),
        none: t("instances.qa.none"),
        run: t("instances.qa.run"),
        confirmTitle: t("instances.qa.confirmTitle", { key: issueKey }),
        confirm: t("instances.qa.confirm"),
        confirmButton: t("instances.qa.confirmButton"),
        inputLabel: t("setup.runs.note"),
        inputHelp: t("instances.qa.noteHelp"),
        inputRequired: false,
        noteShown: (note) => t("setup.runs.noteShown", { note }),
        revise: t("instances.qa.revise"),
        reviseTitle: t("instances.qa.reviseTitle"),
        reviseIntro: t("instances.qa.reviseIntro"),
        reviseButton: t("instances.qa.reviseButton"),
        changesLabel: t("setup.runs.changes"),
        cancelConfirm: t("instances.qa.cancelConfirm"),
      }}
      role="qa"
      staff={staff}
      // Without an instance every action would be refused: read only.
      readOnly={readOnly || instance === null}
      // An instance's app acts only on its own worktree (JSW-29): the others' runs show their actions disabled.
      copy={{ reason: instance?.read_only ?? "" }}
      heading={heading}
      blocked={instance?.state === "stale" ? t("instances.run.stale") : ""}
      result={(run) => (
        <>
          {isQaOutcome(run.outcome) && (
            <Stack direction="row" sx={{ gap: 1, alignItems: "center", flexWrap: "wrap" }} data-testid={`${testId}-outcome`}>
              <StateBadge state={QA_BADGE[run.outcome]} label={t(`instances.qa.outcome.${run.outcome}`)} size="small" testId={`${testId}-outcome-badge`} />
              <Typography variant="body2" dir="auto" data-testid={`${testId}-marker`}>{run.marker}</Typography>
            </Stack>
          )}
          {run.kind === "qa" && !isLive(run) && run.finished !== null && (
            <QaEvidence runId={run.id} finished={run.finished} headingLevel={headingLevel} testId={`${testId}-evidence`} />
          )}
        </>
      )}
      onChanged={onChanged}
      headingLevel={headingLevel}
      testId={testId}
    />
  );
}
