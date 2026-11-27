import { useTranslation } from "react-i18next";

import { getInstanceRuns, requestExecutorRun } from "../../api/setup";
import type { Instance } from "../../api/types";
import SkillRunPanel from "./SkillRunPanel";

type Props = { slug: string; instance: Instance; staff: boolean; onChanged: () => void; testId: string };

/**
 * **The executor, run in an issue's worktree** (onboarding slice 6a): `/jira-sdlc:jira-task-executor` with an optional
 * note (the skill's arguments). The skill does the work (the instance, the commits, the PR, the issue's status); the
 * server reads it back when the run ends.
 */
export default function ExecutorRunPanel({ slug, instance, staff, onChanged, testId }: Props) {
  const { t } = useTranslation();
  return (
    <SkillRunPanel
      slug={slug}
      initial={instance.last_run}
      source={{
        start: (note, profile) => requestExecutorRun(slug, instance.id, note, "executor", profile),
        latest: () => getInstanceRuns(slug, instance.id).then((runs) => runs.latest),
      }}
      texts={{
        title: t("instances.run.title"),
        intro: t("instances.run.intro"),
        none: t("instances.run.none"),
        run: t("instances.run.run"),
        confirmTitle: t("instances.run.confirmTitle", { key: instance.issue_key }),
        confirm: t("instances.run.confirm", { n: instance.n }),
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
      // The server refuses the rest with its reason (another run live in this worktree, the worktree gone).
      blocked={instance.state === "stale" ? t("instances.run.stale") : ""}
      onChanged={onChanged}
      testId={testId}
    />
  );
}
