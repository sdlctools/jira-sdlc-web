import { useTranslation } from "react-i18next";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";

import { getInstanceRuns, requestExecutorRun } from "../../api/setup";
import type { SetupRun } from "../../api/setup";
import type { Instance } from "../../api/types";
import { StateBadge } from "../../design-system/components/feedback";
import SkillRunPanel from "./SkillRunPanel";

type Props = {
  slug: string;
  issueKey: string;
  /**
   * Where a run starts: the issue's instance (its worktree). `null` = none (never planned with a worktree, or wiped):
   * the run is shown read only, with no run, follow-up, stop or answer offered (the server needs the worktree for each).
   */
  instance: (Pick<Instance, "id" | "n" | "state"> & { read_only?: string }) | null;
  /** The run shown: the instance's latest (the Instances tab), or the issue's by key (the issue view, JSW-23). */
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
 * **The reviewer, run in an issue's worktree** (onboarding slice 6c): `/jira-sdlc:jira-task-reviewer` with an optional
 * note. It reviews the issue's pull request(s) and posts its verdict to GitHub and Jira (a rejection sends the issue
 * back to In Progress); it never merges, and at the end asks here whether to move what it approved to Done.
 */
export default function ReviewerRunPanel({ slug, issueKey, instance, latest, staff, readOnly = false, heading, onChanged, headingLevel, testId }: Props) {
  const { t } = useTranslation();
  return (
    <SkillRunPanel
      slug={slug}
      initial={latest}
      source={{
        start: (note, profile) =>
          instance === null ? Promise.reject(new Error("no instance")) : requestExecutorRun(slug, instance.id, note, "reviewer", profile),
        latest: () => (instance === null ? Promise.resolve(latest) : getInstanceRuns(slug, instance.id, "reviewer").then((runs) => runs.latest)),
      }}
      texts={{
        title: t("instances.review.title"),
        intro: t("instances.review.intro"),
        none: t("instances.review.none"),
        run: t("instances.review.run"),
        confirmTitle: t("instances.review.confirmTitle", { key: issueKey }),
        confirm: t("instances.review.confirm"),
        confirmButton: t("instances.review.confirmButton"),
        inputLabel: t("setup.runs.note"),
        inputHelp: t("instances.review.noteHelp"),
        inputRequired: false,
        noteShown: (note) => t("setup.runs.noteShown", { note }),
        revise: t("instances.review.ask"),
        reviseTitle: t("instances.review.askTitle"),
        reviseIntro: t("instances.review.askIntro"),
        reviseButton: t("instances.review.askButton"),
        changesLabel: t("instances.review.question"),
        cancelConfirm: t("instances.review.cancelConfirm"),
      }}
      role="reviewer"
      staff={staff}
      // Without an instance every action would be refused: read only.
      readOnly={readOnly || instance === null}
      // An instance's app acts only on its own worktree (JSW-29): the others' runs show their actions disabled.
      copy={{ reason: instance?.read_only ?? "" }}
      heading={heading}
      blocked={instance?.state === "stale" ? t("instances.run.stale") : ""}
      result={(run) =>
        run.outcome === "approved" || run.outcome === "changes_requested" ? (
          <Stack direction="row" sx={{ gap: 1, alignItems: "center", flexWrap: "wrap" }} data-testid={`${testId}-verdict`}>
            <StateBadge
              state={run.outcome === "approved" ? "done" : "failed"}
              label={t(`instances.review.verdict.${run.outcome}`)}
              size="small"
              testId={`${testId}-verdict-badge`}
            />
            <Typography variant="body2" dir="auto">{run.marker}</Typography>
          </Stack>
        ) : null
      }
      onChanged={onChanged}
      headingLevel={headingLevel}
      testId={testId}
    />
  );
}
