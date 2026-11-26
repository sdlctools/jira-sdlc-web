import { useTranslation } from "react-i18next";
import Typography from "@mui/material/Typography";

import { getAssignerRuns, requestAssignerRun, type SetupRun } from "../../api/setup";
import SkillRunPanel from "./SkillRunPanel";

type Props = { slug: string; initial: SetupRun | null; staff: boolean; onChanged: () => void };

/**
 * **Plan work with the assigner** (onboarding slice 6b): `/jira-sdlc:jira-task-assigner <request>` in the project's
 * main checkout. It investigates, asks what's unclear (closed questions as cards; an open one ends its run, and the
 * human's **Reply** resumes the session), then creates the Jira issues, their branches and worktrees. When it ends the
 * server syncs them, so the new worktrees appear on this tab with their instances.
 */
export default function AssignerPanel({ slug, initial, staff, onChanged }: Props) {
  const { t } = useTranslation();
  return (
    <SkillRunPanel
      slug={slug}
      initial={initial}
      source={{
        start: (request) => requestAssignerRun(slug, request),
        latest: () => getAssignerRuns(slug).then((runs) => runs.latest),
      }}
      texts={{
        title: t("instances.assigner.title"),
        intro: t("instances.assigner.intro"),
        none: t("instances.assigner.none"),
        run: t("instances.assigner.run"),
        confirmTitle: t("instances.assigner.confirmTitle"),
        confirm: t("instances.assigner.confirm"),
        confirmButton: t("instances.assigner.confirmButton"),
        inputLabel: t("instances.assigner.request"),
        inputHelp: t("instances.assigner.requestHelp"),
        inputRequired: true,
        noteShown: (request) => t("instances.assigner.requestShown", { request }),
        revise: t("instances.assigner.reply"),
        reviseTitle: t("instances.assigner.replyTitle"),
        reviseIntro: t("instances.assigner.replyIntro"),
        reviseButton: t("instances.assigner.replyButton"),
        changesLabel: t("instances.assigner.answer"),
        cancelConfirm: t("instances.assigner.cancelConfirm"),
      }}
      staff={staff}
      result={(run) =>
        run.issue_keys.length > 0 ? (
          <Typography variant="body2" data-testid="assigner-run-issues">
            {t("instances.assigner.created", { keys: run.issue_keys.join(", ") })}
          </Typography>
        ) : null
      }
      onChanged={onChanged}
      headingLevel="h3"
      testId="assigner-run"
    />
  );
}
