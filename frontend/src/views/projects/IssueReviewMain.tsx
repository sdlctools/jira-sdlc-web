import { useState, type ReactNode } from "react";
import { Link as RouterLink, useParams } from "react-router";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import ArrowBackRoundedIcon from "@mui/icons-material/ArrowBackRounded";
import OpenInNewRoundedIcon from "@mui/icons-material/OpenInNewRounded";
import TaskAltRoundedIcon from "@mui/icons-material/TaskAltRounded";
import { useTheme } from "@mui/material/styles";

import { refusalText } from "../../api/client";
import { approveIssue, getIssueReview, reviewRefusal, saveIssueReview, type IssueEdit, type IssueReview } from "../../api/review";
import { InlineAlert } from "../../design-system/components/feedback";
import { TextInputField } from "../../design-system/components/forms";
import { LoadingLine } from "../../design-system/components/states";
import { MarkdownText } from "../../design-system/patterns/content";
import { useIsStaff } from "../auth/AuthProvider";
import { usePageTitle } from "../main/pageTitle";
import { useUnsavedWorkGuard } from "../main/unsavedWork";
import ScreenHeader from "../shared/ScreenHeader";
import { useLoad } from "../shared/useLoad";

type Refused = { reason: string; text: string };
const refusal = (cause: unknown): Refused => ({ reason: reviewRefusal(cause) ?? "jira", text: refusalText(cause) });

/**
 * `/projects/:slug/issues/:key` — **review an issue an assigner run created** (JSW-17): its summary and
 * description as Jira holds them now (read live, the description as Markdown), edited and saved back to Jira
 * (only what changed; a field Jira changed meanwhile is refused, not overwritten), and approved. Approval is a
 * comment on the issue and information only: the executor and the reviewer run whether or not it is given.
 * Editing and approving need a staff session.
 */
export default function IssueReviewMain() {
  const { t } = useTranslation();
  const theme = useTheme();
  const { slug = "", key = "" } = useParams();
  usePageTitle(key || undefined);
  const loaded = useLoad(() => getIssueReview(slug, key), `issue-review:${slug}:${key}`);
  // A newer answer than the first load (a save, an approval, a reload); `version` remounts the form on it.
  const [latest, setLatest] = useState<{ key: string; issue: IssueReview; version: number; saved: boolean } | null>(null);
  const issue = latest?.key === key ? latest.issue : loaded.data;
  const show = (next: IssueReview, saved = false) => setLatest((was) => ({ key, issue: next, version: (was?.version ?? 0) + 1, saved }));

  // The arrow points back: left in English, right in Hebrew.
  const BackIcon = <ArrowBackRoundedIcon sx={{ transform: theme.direction === "rtl" ? "scaleX(-1)" : undefined }} />;
  const back = (
    <Button component={RouterLink} to={`/projects/${slug}/instances`} startIcon={BackIcon} data-testid="issue-review-back">
      {t("issueReview.back")}
    </Button>
  );

  if (issue === undefined && loaded.loading) return <LoadingLine testId="issue-review-loading">{t("issueReview.loading")}</LoadingLine>;
  if (issue === undefined) {
    const why = refusal(loaded.error);
    return (
      <Stack sx={{ gap: 2, alignItems: "flex-start" }}>
        {back}
        <InlineAlert
          severity={why.reason === "not_reviewable" || why.reason === "not_found" ? "warning" : "error"}
          title={t("issueReview.loadError", { key })}
          testId="issue-review-error"
        >
          <Stack component="span" sx={{ gap: 0.5 }}>
            <span>{t(`issueReview.refusal.${why.reason}`, { defaultValue: t("issueReview.refusal.jira") })}</span>
            <span dir="auto">{why.text}</span>
          </Stack>
        </InlineAlert>
      </Stack>
    );
  }

  return (
    <Box sx={{ display: "flex", flexDirection: "column", gap: 2, maxWidth: 1100 }}>
      <Box>{back}</Box>
      <ScreenHeader
        title={issue.key}
        subtitle={<span dir="auto" data-testid="issue-review-summary">{issue.summary}</span>}
        actions={
          issue.url !== "" ? (
            <Button variant="outlined" href={issue.url} target="_blank" rel="noreferrer" endIcon={<OpenInNewRoundedIcon />} data-testid="issue-review-jira">
              {t("issueReview.openInJira")}
            </Button>
          ) : undefined
        }
      />
      <Typography variant="body2" sx={{ color: "text.secondary" }} data-testid="issue-review-facts">
        {t("issueReview.facts", { type: issue.type || "—", status: issue.status || "—" })}
      </Typography>
      <Approval key={`approval-${latest?.version ?? 0}`} slug={slug} issue={issue} onIssue={show} />
      {issue.kept.length > 0 && (
        <InlineAlert severity="warning" title={t("issueReview.keptTitle")} testId="issue-review-kept">
          {t("issueReview.kept", { types: issue.kept.join(", ") })}
        </InlineAlert>
      )}
      {latest?.saved === true && <InlineAlert severity="success" testId="issue-review-saved">{t("issueReview.saved")}</InlineAlert>}
      <ReviewForm key={`form-${latest?.version ?? 0}`} slug={slug} issue={issue} onIssue={show} />
    </Box>
  );
}

type PartProps = { slug: string; issue: IssueReview; onIssue: (issue: IssueReview, saved?: boolean) => void };

/** Approved (by whom, when), or not yet; staff can approve. It gates nothing, and says so. */
function Approval({ slug, issue, onIssue }: PartProps) {
  const { t, i18n } = useTranslation();
  const staff = useIsStaff();
  const [busy, setBusy] = useState(false);
  const [refused, setRefused] = useState<Refused | null>(null);
  const approval = issue.approval;
  const when = (v: string) => {
    const date = new Date(v);
    return Number.isNaN(date.getTime()) ? v : new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium", timeStyle: "short" }).format(date);
  };
  const approve = async () => {
    setBusy(true);
    setRefused(null);
    try {
      onIssue(await approveIssue(slug, issue.key));
    } catch (cause) {
      setRefused(refusal(cause));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Stack sx={{ gap: 1 }}>
      {approval !== null ? (
        <InlineAlert severity="success" title={t("issueReview.approved")} testId="issue-review-approval">
          <span dir="auto">{t("issueReview.approvedBy", { by: approval.by, when: when(approval.at) })}</span>
        </InlineAlert>
      ) : (
        <InlineAlert
          severity="info"
          title={t("issueReview.notApproved")}
          action={
            staff ? (
              <Button color="inherit" startIcon={<TaskAltRoundedIcon />} onClick={() => void approve()} disabled={busy} data-testid="issue-review-approve">
                {t("issueReview.approve")}
              </Button>
            ) : undefined
          }
          testId="issue-review-approval"
        >
          {t("issueReview.approvalGatesNothing")}
        </InlineAlert>
      )}
      {refused !== null && <RefusedAlert refused={refused} title={t("issueReview.approveRefused")} testId="issue-review-approve-refused" />}
    </Stack>
  );
}

/** The summary and the description (Markdown) — staff edit them and save to Jira; others read them. */
function ReviewForm({ slug, issue, onIssue }: PartProps) {
  const { t } = useTranslation();
  const staff = useIsStaff();
  const [summary, setSummary] = useState(issue.summary);
  const [description, setDescription] = useState(issue.description);
  const [preview, setPreview] = useState(!staff);
  const [busy, setBusy] = useState(false);
  const [refused, setRefused] = useState<Refused | null>(null);
  const summaryChanged = summary.trim() !== issue.summary;
  const descriptionChanged = description.trim() !== issue.description;
  const dirty = summaryChanged || descriptionChanged;
  const summaryEmpty = summary.trim() === "";
  useUnsavedWorkGuard(staff && dirty);

  const save = async () => {
    setBusy(true);
    setRefused(null);
    const edit: IssueEdit = { base: { summary: issue.summary, description: issue.description } };
    if (summaryChanged) edit.summary = summary;
    if (descriptionChanged) edit.description = description;
    try {
      // The form remounts on the issue as Jira now holds it.
      onIssue(await saveIssueReview(slug, issue.key, edit), true);
    } catch (cause) {
      setRefused(refusal(cause));
      setBusy(false);
    }
  };
  const reload = async () => {
    setRefused(null);
    try {
      onIssue(await getIssueReview(slug, issue.key));
    } catch (cause) {
      setRefused(refusal(cause));
    }
  };
  const discard = () => {
    setSummary(issue.summary);
    setDescription(issue.description);
    setRefused(null);
  };

  return (
    <Box component="section" aria-labelledby="issue-review-edit-title" sx={{ display: "flex", flexDirection: "column", gap: 2 }}>
      <Typography variant="h6" component="h2" id="issue-review-edit-title">
        {staff ? t("issueReview.editTitle") : t("issueReview.readTitle")}
      </Typography>
      {!staff && <Typography variant="body2" sx={{ color: "text.secondary" }} data-testid="issue-review-staff-only">{t("issueReview.staffOnly")}</Typography>}
      {staff && (
        <>
          <TextInputField
            label={t("issueReview.summary")}
            value={summary}
            onChange={setSummary}
            error={summaryEmpty}
            helperText={summaryEmpty ? t("issueReview.summaryRequired") : undefined}
            dir="auto"
            disabled={busy}
            testId="issue-review-summary-input"
          />
          <TextInputField
            label={t("issueReview.description")}
            value={description}
            onChange={setDescription}
            helperText={t("issueReview.descriptionHelp")}
            dir="auto"
            multiline
            rows={14}
            monospace
            disabled={busy}
            testId="issue-review-description-input"
          />
          <Stack direction="row" sx={{ gap: 1, flexWrap: "wrap", alignItems: "center" }}>
            <Button variant="contained" onClick={() => void save()} disabled={!dirty || summaryEmpty || busy} data-testid="issue-review-save">
              {busy ? t("issueReview.saving") : t("issueReview.save")}
            </Button>
            <Button onClick={discard} disabled={!dirty || busy} data-testid="issue-review-discard">{t("issueReview.discard")}</Button>
            <Box sx={{ flexGrow: 1 }} />
            <Button onClick={() => setPreview((p) => !p)} aria-pressed={preview} data-testid="issue-review-preview-toggle">
              {preview ? t("issueReview.hidePreview") : t("issueReview.showPreview")}
            </Button>
          </Stack>
          {dirty && !busy && <Typography variant="caption" sx={{ color: "text.secondary" }} data-testid="issue-review-unsaved">{t("issueReview.unsaved")}</Typography>}
          {refused !== null && (
            <RefusedAlert
              refused={refused}
              title={t("issueReview.saveRefused")}
              action={refused.reason === "changed" ? (
                <Button color="inherit" onClick={() => void reload()} data-testid="issue-review-reload">{t("issueReview.reload")}</Button>
              ) : undefined}
              testId="issue-review-save-refused"
            />
          )}
        </>
      )}
      {preview && (
        <Box sx={{ border: 1, borderColor: "divider", borderRadius: 1, p: 2 }} data-testid="issue-review-preview">
          {(staff ? description : issue.description).trim() === "" ? (
            <Typography sx={{ color: "text.secondary" }}>{t("issueReview.noDescription")}</Typography>
          ) : (
            <MarkdownText markdown={staff ? description : issue.description} headingOffset={2} testId="issue-review-preview-text" />
          )}
        </Box>
      )}
    </Box>
  );
}

function RefusedAlert({ refused, title, action, testId }: { refused: Refused; title: string; action?: ReactNode; testId: string }) {
  const { t } = useTranslation();
  return (
    <InlineAlert severity="error" title={title} action={action} testId={testId}>
      <Stack component="span" sx={{ gap: 0.5 }}>
        <span>{t(`issueReview.refusal.${refused.reason}`, { defaultValue: t("issueReview.refusal.jira") })}</span>
        <span dir="auto">{refused.text}</span>
      </Stack>
    </InlineAlert>
  );
}
