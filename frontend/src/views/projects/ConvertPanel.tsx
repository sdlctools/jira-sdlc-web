import { Fragment } from "react";
import { Link as RouterLink } from "react-router";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Link from "@mui/material/Link";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";

import { requestConvertRun, type SetupRun } from "../../api/setup";
import { StateBadge } from "../../design-system/components/feedback";
import { issuePath } from "../../lib/workspace/issuePath";
import { useInstance } from "../auth/AuthProvider";
import { askedOf, notConvertedWhy } from "./convertState";
import type { GoOnDraft } from "./goOn";
import SkillRunPanel from "./SkillRunPanel";

type Props = {
  slug: string;
  instanceId: number;
  /** Its latest convert run, null when it has none; a newer one given later is shown in its place. */
  initial: SetupRun | null;
  staff: boolean;
  /** Why a new convert can't start now ("" = it can): an op under way, its worktree not made. */
  blocked?: string;
  /** The person goes on beside a linked subagent at work in the worktree. */
  anyway?: boolean;
  /** The issue view's run row (JSW-23): the run that made the issue, shown, never acted on; no heading of its own. */
  readOnly?: boolean;
  heading?: boolean;
  /** Continue's words, not sent yet, kept by the screen (none where the panel is read only). */
  draft?: GoOnDraft | null;
  onDraft?: (draft: GoOnDraft) => void;
  onChanged: () => void;
  testId: string;
};

/**
 * **Convert to issue** (JSW-123): the assigner's playground mode (`/jira-sdlc:jira-task-assigner
 * mode=playground-to-issue`) run in the playground's worktree. It creates one Jira issue for what the diff does, renames
 * the branches in place to the issue's, pushes them and opens the PRs, asking as cards like any run. On `CONVERTED` the
 * playground becomes that issue (its page opens the issue view); a run that ends without the marker leaves the
 * playground a playground, and this panel says why, with Continue (the same conversion goes on) and Start over.
 */
export default function ConvertPanel({ slug, instanceId, initial, staff, blocked = "", anyway = false, readOnly = false, heading, draft = null, onDraft = () => undefined, onChanged, testId }: Props) {
  const { t } = useTranslation();
  // An instance never creates a Jira issue (JSW-29): it converts nothing, as it plans nothing.
  const instance = useInstance();
  return (
    <SkillRunPanel
      slug={slug}
      initial={initial}
      source={{ start: (note, profile) => (anyway ? requestConvertRun(slug, instanceId, note, profile, true) : requestConvertRun(slug, instanceId, note, profile)), anyway }}
      texts={{
        title: t("playgrounds.convert.title"),
        intro: t("playgrounds.convert.intro"),
        none: t("playgrounds.convert.none"),
        run: t("playgrounds.convert.run"),
        confirmTitle: t("playgrounds.convert.confirmTitle"),
        confirm: t("playgrounds.convert.confirm"),
        confirmButton: t("playgrounds.convert.confirmButton"),
        inputLabel: t("playgrounds.convert.note"),
        inputHelp: t("playgrounds.convert.noteHelp"),
        inputRequired: false,
        noteShown: (note) => t("playgrounds.convert.noteShown", { note }),
        cancelConfirm: t("playgrounds.convert.cancelConfirm"),
      }}
      goOn={{
        why: (run) => {
          const why = notConvertedWhy(run);
          return why === null ? null : <NotConverted run={run} why={why} testId={`${testId}-why`} />;
        },
        badge: t("playgrounds.convert.notConverted"),
        draft,
        onDraft,
        overTitle: t("playgrounds.convert.overTitle"),
        overWarning: t("playgrounds.convert.overWarning"),
      }}
      role="assigner"
      staff={staff}
      copy={instance !== null ? { reason: t("instanceGuard.assigner"), text: t("instanceGuard.assigner") } : undefined}
      blocked={blocked}
      readOnly={readOnly}
      heading={heading}
      startable={!readOnly}
      // The note's mode line is the app's to the skill, not what was asked: shown without it, and nothing when that's all.
      renderNote={(note, id) => {
        const asked = askedOf(note);
        return asked === "" ? null : (
          <Typography variant="body2" dir="auto" sx={{ whiteSpace: "pre-wrap" }} data-testid={id}>
            {t("playgrounds.convert.noteShown", { note: asked })}
          </Typography>
        );
      }}
      result={(run) => <ConvertResult run={run} testId={`${testId}-result`} />}
      onChanged={onChanged}
      headingLevel="h3"
      testId={testId}
    />
  );
}

/** What a converted run made: its issue and its pull requests. */
function ConvertResult({ run, testId }: { run: SetupRun; testId: string }) {
  const { t } = useTranslation();
  if (run.outcome !== "converted" || run.issue_key === "") return null;
  return (
    <Stack sx={{ gap: 0.5 }} data-testid={testId}>
      <Stack direction="row" sx={{ gap: 1, alignItems: "center", flexWrap: "wrap" }}>
        <StateBadge state="done" label={t("playgrounds.convert.converted")} size="small" testId={`${testId}-badge`} />
        <RouterLink to={issuePath(run.issue_key, "issue")} data-testid={`${testId}-issue`}>
          <span dir="ltr">{run.issue_key}</span>
        </RouterLink>
      </Stack>
      {(run.prs ?? []).length > 0 && (
        <Typography variant="body2" data-testid={`${testId}-prs`}>
          {t("playgrounds.convert.prs")}{" "}
          {(run.prs ?? []).map((pr, i) => (
            <Fragment key={pr.url}>
              {i > 0 && ", "}
              <Link href={pr.url} target="_blank" rel="noreferrer" dir="ltr">{`${pr.slug}#${pr.number}`}</Link>
            </Fragment>
          ))}
        </Typography>
      )}
    </Stack>
  );
}

/** Why a run ended without converting: the skill's reason (it names what it had already made), or the run's error. */
function NotConverted({ run, why, testId }: { run: SetupRun; why: "reason" | "error" | "noMarker"; testId: string }) {
  const { t } = useTranslation();
  const byWhom = (run.cancelled_by ?? "") !== "" ? t("setup.runs.goOn.stoppedBy", { name: run.cancelled_by }) : t("setup.runs.goOn.stopped");
  const detail = why === "reason" ? run.marker.replace(/^NOT CONVERTED:\s*/, "") : why !== "error" ? "" : run.status === "cancelled" ? byWhom : run.error;
  return (
    <Box data-testid={testId}>
      {t(`playgrounds.convert.why.${why}`)}
      {detail !== "" && (
        <Typography variant="body2" dir="auto" sx={{ overflowWrap: "anywhere" }} data-testid={`${testId}-detail`}>{detail}</Typography>
      )}
    </Box>
  );
}
