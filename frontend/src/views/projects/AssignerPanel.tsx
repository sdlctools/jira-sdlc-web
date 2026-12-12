import { Fragment } from "react";
import { Link as RouterLink } from "react-router";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Typography from "@mui/material/Typography";

import { requestAssignerRun, type SetupRun } from "../../api/setup";
import { MarkdownText } from "../../design-system/patterns/content";
import { useInstance } from "../auth/AuthProvider";
import SkillRunPanel from "./SkillRunPanel";

type Props = {
  slug: string;
  initial: SetupRun | null;
  staff: boolean;
  /** An earlier run on the issue view: shown, not acted on. */
  readOnly?: boolean;
  /** `false` inside the issue view's run row (`SkillRunPanel`). */
  heading?: boolean;
  onChanged: () => void;
  /** A new plan starts here (the project's Instances tab); `false` on an issue's view, which follows its own run. */
  startable?: boolean;
  /** Where each issue the run created links: its review screen, or its issue view (JSW-23). */
  issuePath?: (key: string) => string;
  headingLevel?: "h3" | "h4";
  testId?: string;
};

/**
 * **Plan work with the assigner** (onboarding slice 6b): `/jira-sdlc:jira-task-assigner <request>` in the project's
 * main checkout. It investigates, asks what's unclear (closed questions as cards; an open one ends its run, and the
 * human's **Reply** resumes the session), then creates the Jira issues, their branches and worktrees. When it ends the
 * server syncs them, so the new worktrees appear on this tab with their instances. Each issue it made links to its
 * review screen (JSW-17): read, edit and approve it there.
 */
export default function AssignerPanel({
  slug, initial, staff, readOnly = false, heading, onChanged, startable = true, issuePath = (key) => `/projects/${slug}/issues/${key}`, headingLevel = "h3", testId = "assigner-run",
}: Props) {
  const { t } = useTranslation();
  // An instance never runs the assigner (JSW-29): it plans from the main checkout, creating Jira issues and branches.
  const instance = useInstance();
  return (
    <SkillRunPanel
      slug={slug}
      initial={initial}
      source={{
        start: (request, profile) => requestAssignerRun(slug, request, profile),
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
      role="assigner"
      staff={staff}
      readOnly={readOnly}
      copy={instance !== null ? { reason: t("instanceGuard.assigner"), text: t("instanceGuard.assigner") } : undefined}
      heading={heading}
      startable={startable}
      // The request is written in Markdown (headings, emphasis, lists): drawn, as the Description tab draws an issue's. Its
      // headings go under the panel's (inside the issue view's row, an h2, they start at h3).
      renderNote={(request, id) => (
        <>
          <Typography variant="caption" component="p" sx={{ color: "text.secondary" }}>{t("instances.assigner.requestLabel")}</Typography>
          <Box sx={{ borderInlineStart: 3, borderColor: "divider", paddingInlineStart: 1.5 }}>
            <MarkdownText markdown={request} headingOffset={heading === false ? 2 : headingLevel === "h3" ? 3 : 4} dense testId={id} />
          </Box>
        </>
      )}
      result={(run) =>
        run.issue_keys.length > 0 ? (
          <>
            <Typography variant="body2" data-testid={`${testId}-issues`}>
              {t("instances.assigner.created")}{" "}
              {run.issue_keys.map((key, i) => (
                <Fragment key={key}>
                  {i > 0 && ", "}
                  <RouterLink to={issuePath(key)} data-testid={`${testId}-review-${key}`}>
                    <span dir="ltr">{key}</span>
                  </RouterLink>
                </Fragment>
              ))}
            </Typography>
            <Typography variant="caption" component="p" sx={{ color: "text.secondary" }}>{t("instances.assigner.reviewHint")}</Typography>
            {/* JSW-128: its issues are Jira's; a report without its line is said, never a lost record. */}
            {run.outcome === "unmarked" && (
              <Typography variant="caption" component="p" sx={{ color: "text.secondary" }} data-testid={`${testId}-unmarked`}>
                {t("instances.assigner.unmarked")}
              </Typography>
            )}
          </>
        ) : null
      }
      onChanged={onChanged}
      headingLevel={headingLevel}
      testId={testId}
    />
  );
}
