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
 * **The executor, run in an issue's worktree** (onboarding slice 6a): `/jira-sdlc:jira-task-executor` with an optional
 * note (the skill's arguments). The skill does the work (the instance, the commits, the PR, the issue's status); the
 * server reads it back when the run ends. A run in resolve mode (a merge-conflict pause's resolver, JSW-33) ends on its
 * marker, `CONFLICT RESOLVED …` or `CONFLICT NOT RESOLVED: <reason>`, shown as its outcome.
 */
export default function ExecutorRunPanel({ slug, issueKey, instance, latest, staff, readOnly = false, heading, onChanged, headingLevel, testId }: Props) {
  const { t } = useTranslation();
  return (
    <SkillRunPanel
      slug={slug}
      initial={latest}
      source={{
        start: (note, profile) =>
          instance === null ? Promise.reject(new Error("no instance")) : requestExecutorRun(slug, instance.id, note, "executor", profile),
        latest: () => (instance === null ? Promise.resolve(latest) : getInstanceRuns(slug, instance.id).then((runs) => runs.latest)),
      }}
      texts={{
        title: t("instances.run.title"),
        intro: t("instances.run.intro"),
        none: t("instances.run.none"),
        run: t("instances.run.run"),
        confirmTitle: t("instances.run.confirmTitle", { key: issueKey }),
        confirm: t("instances.run.confirm", { n: instance?.n ?? "?" }),
        confirmButton: t("instances.run.confirmButton"),
        inputLabel: t("setup.runs.note"),
        inputHelp: t("instances.run.noteHelp"),
        inputRequired: false,
        noteShown: (note) => t("setup.runs.noteShown", { note }),
        revise: t("setup.runs.revise"),
        reviseTitle: t("setup.runs.reviseTitle"),
        reviseIntro: t("instances.run.reviseIntro"),
        reviseButton: t("setup.runs.reviseButton"),
        changesLabel: t("setup.runs.changes"),
        cancelConfirm: t("instances.run.cancelConfirm"),
      }}
      role="executor"
      staff={staff}
      // Without an instance every action would be refused: read only.
      readOnly={readOnly || instance === null}
      // An instance's app acts only on its own worktree (JSW-29): the others' runs show their actions disabled.
      copy={{ reason: instance?.read_only ?? "" }}
      heading={heading}
      // The server refuses the rest with its reason (another run live in this worktree, the worktree gone).
      blocked={instance?.state === "stale" ? t("instances.run.stale") : ""}
      result={(run) =>
        run.outcome === "resolved" || run.outcome === "not_resolved" ? (
          <Stack direction="row" sx={{ gap: 1, alignItems: "center", flexWrap: "wrap" }} data-testid={`${testId}-resolved`}>
            <StateBadge
              state={run.outcome === "resolved" ? "done" : "failed"}
              label={t(`instances.run.outcome.${run.outcome}`)}
              size="small"
              testId={`${testId}-resolved-badge`}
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
