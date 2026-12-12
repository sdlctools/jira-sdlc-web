import { Fragment } from "react";
import { Link as RouterLink } from "react-router";
import { useTranslation } from "react-i18next";
import Link from "@mui/material/Link";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";

import { requestConvertRun, type SetupRun } from "../../api/setup";
import { InlineAlert, StateBadge } from "../../design-system/components/feedback";
import { issuePath } from "../../lib/workspace/issuePath";
import { useInstance } from "../auth/AuthProvider";
import { askedOf, notConvertedWhy } from "./convertState";
import SkillRunPanel from "./SkillRunPanel";

type Props = {
  slug: string;
  instanceId: number;
  /** Its latest convert run, null when it has none. */
  initial: SetupRun | null;
  staff: boolean;
  /** Why a new convert can't start now ("" = it can): an op under way, its worktree not made. */
  blocked?: string;
  /** The issue view's run row (JSW-23): the run that made the issue, shown, never acted on; no heading of its own. */
  readOnly?: boolean;
  heading?: boolean;
  onChanged: () => void;
  testId: string;
};

/**
 * **Convert to issue** (JSW-123): the assigner's playground mode (`/jira-sdlc:jira-task-assigner
 * mode=playground-to-issue`) run in the playground's worktree. It creates one Jira issue for what the diff does, renames
 * the branches in place to the issue's, pushes them and opens the PRs, asking as cards like any run. On `CONVERTED` the
 * playground becomes that issue (its page opens the issue view); a run that ends without the marker leaves the
 * playground as it was, and this panel says why.
 */
export default function ConvertPanel({ slug, instanceId, initial, staff, blocked = "", readOnly = false, heading, onChanged, testId }: Props) {
  const { t } = useTranslation();
  // An instance never creates a Jira issue (JSW-29): it converts nothing, as it plans nothing.
  const instance = useInstance();
  return (
    <SkillRunPanel
      slug={slug}
      initial={initial}
      source={{ start: (note, profile) => requestConvertRun(slug, instanceId, note, profile) }}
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
        revise: t("playgrounds.convert.reply"),
        reviseTitle: t("playgrounds.convert.replyTitle"),
        reviseIntro: t("playgrounds.convert.replyIntro"),
        reviseButton: t("playgrounds.convert.replyButton"),
        changesLabel: t("playgrounds.convert.answer"),
        cancelConfirm: t("playgrounds.convert.cancelConfirm"),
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

function ConvertResult({ run, testId }: { run: SetupRun; testId: string }) {
  const { t } = useTranslation();
  if (run.outcome === "converted" && run.issue_key !== "") {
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
  const why = notConvertedWhy(run);
  if (why === null) return null;
  const detail = why === "reason" ? run.marker.replace(/^NOT CONVERTED:\s*/, "") : why === "error" ? run.error : "";
  // No marker may still mean the issue was made before it stopped: a reply goes on from there, a new Convert makes a
  // second issue (backlog 377). Reply where the run offers it, else a look in Jira first.
  const again = why === "reason" ? "" : t(run.revisable ? "playgrounds.convert.again.reply" : "playgrounds.convert.again.check");
  return (
    <InlineAlert severity="warning" testId={testId}>
      {t(`playgrounds.convert.why.${why}`)}
      {detail !== "" && (
        <>
          {" "}
          <Typography component="span" variant="body2" dir="auto" data-testid={`${testId}-detail`}>{detail}</Typography>
        </>
      )}
      {again !== "" && (
        <Typography variant="body2" sx={{ mt: 0.5 }} data-testid={`${testId}-again`}>{again}</Typography>
      )}
    </InlineAlert>
  );
}
