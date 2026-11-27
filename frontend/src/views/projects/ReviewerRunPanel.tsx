import { useTranslation } from "react-i18next";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";

import { getInstanceRuns, requestExecutorRun } from "../../api/setup";
import type { Instance } from "../../api/types";
import { StateBadge } from "../../design-system/components/feedback";
import SkillRunPanel from "./SkillRunPanel";

type Props = { slug: string; instance: Instance; staff: boolean; onChanged: () => void; testId: string };

/**
 * **The reviewer, run in an issue's worktree** (onboarding slice 6c): `/jira-sdlc:jira-task-reviewer` with an optional
 * note. It reviews the issue's pull request(s) and posts its verdict to GitHub and Jira (a rejection sends the issue
 * back to In Progress); it never merges, and at the end asks here whether to move what it approved to Done.
 */
export default function ReviewerRunPanel({ slug, instance, staff, onChanged, testId }: Props) {
  const { t } = useTranslation();
  return (
    <SkillRunPanel
      slug={slug}
      initial={instance.last_review}
      source={{
        start: (note, profile) => requestExecutorRun(slug, instance.id, note, "reviewer", profile),
        latest: () => getInstanceRuns(slug, instance.id, "reviewer").then((runs) => runs.latest),
      }}
      texts={{
        title: t("instances.review.title"),
        intro: t("instances.review.intro"),
        none: t("instances.review.none"),
        run: t("instances.review.run"),
        confirmTitle: t("instances.review.confirmTitle", { key: instance.issue_key }),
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
      blocked={instance.state === "stale" ? t("instances.run.stale") : ""}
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
      testId={testId}
    />
  );
}
