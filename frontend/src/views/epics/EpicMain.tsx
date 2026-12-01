import { useState, type ReactNode } from "react";
import { Link as RouterLink, useParams } from "react-router";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Link from "@mui/material/Link";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import LinkOffRoundedIcon from "@mui/icons-material/LinkOffRounded";

import { ApiError, refusalText } from "../../api/client";
import { isActivity } from "../../api/events";
import {
  getEpic, getEpicJira, LINK_KINDS, linkToEpic, unlinkFromEpic,
  type Epic, type EpicLinkKind, type Progress, type ProgressCounts,
} from "../../api/epics";
import { IssueStatusChip } from "../../blocks/status";
import { InlineAlert, StateBadge, type StateBadgeState } from "../../design-system/components/feedback";
import { SelectField, TextInputField } from "../../design-system/components/forms";
import { LoadingLine } from "../../design-system/components/states";
import { IconAction } from "../../design-system/components/toolbars";
import { MarkdownText } from "../../design-system/patterns/content";
import { issuePath } from "../../lib/workspace/issuePath";
import { useIsStaff } from "../auth/AuthProvider";
import { usePageTitle } from "../main/pageTitle";
import ScreenHeader from "../shared/ScreenHeader";
import SignInHint from "../shared/SignInHint";
import { useEventRefresh } from "../shared/useEventRefresh";
import { useLoad } from "../shared/useLoad";

const PROGRESS_BADGE: Record<Progress, StateBadgeState> = { done: "done", left: "waiting", unknown: "idle" };

/** One row of a kind's list: its progress, its name linked to its own page, what it says, and its unlink. */
type Row = { id: string; progress: Progress; name: ReactNode; detail?: ReactNode; unlink?: { kind: EpicLinkKind; target: string | number; what: string } };

/**
 * `/epics/:key` — **an epic's page** (JSW-76): the Jira Epic (its summary and status from the read model, its
 * description read live from Jira), then the whole topic, each kind in one place, each row with its state and a link to
 * its own page: its issues and stories (a story's features and state as its page has them), ideas (their open questions,
 * decisions left), backlog items, requests, jobs and refs. Done and left per kind and for the epic. Staff (and the lead)
 * link and unlink here; a thing's own page links it too (`EpicField`). Its events make it read again.
 */
export default function EpicMain() {
  const { t } = useTranslation();
  const staff = useIsStaff();
  const { key = "" } = useParams();
  usePageTitle(key || undefined);
  const [version, setVersion] = useState(0);
  const loaded = useLoad(() => getEpic(key), `epic:${key}:${version}`);
  const [latest, setLatest] = useState<{ key: string; data: Epic } | null>(null);
  const epic = latest?.key === key ? latest.data : loaded.data;
  const [refused, setRefused] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const slug = epic?.project ?? "";
  useEventRefresh(
    (event) => !isActivity(event) && (event.issue_key === key || (slug !== "" && event.project_slug === slug
      && ["idea.", "backlog_", "job."].some((family) => event.type.startsWith(family)))),
    () => { setLatest(null); setVersion((v) => v + 1); },
  );

  if (epic === undefined && loaded.loading) return <LoadingLine testId="epic-loading">{t("epics.loading")}</LoadingLine>;
  if (epic === undefined) {
    const missing = loaded.error instanceof ApiError && loaded.error.status === 404;
    return <InlineAlert severity={missing ? "warning" : "error"} testId="epic-error">{missing ? t("epics.page.notFound", { key }) : t("epics.error")}</InlineAlert>;
  }

  const act = (call: () => Promise<Epic>) => {
    setBusy(true);
    setRefused(null);
    return call().then((data) => { setLatest({ key, data }); return true; }, (cause: unknown) => { setRefused(refusalText(cause)); return false; })
      .finally(() => setBusy(false));
  };
  const unlink = (kind: EpicLinkKind, target: string | number) => void act(() => unlinkFromEpic(key, kind, target));
  const total = (c: ProgressCounts) => (c.unknown > 0 ? t("epics.page.totalUnknown", c) : t("epics.page.total", c));
  const page = (path: string) => `/projects/${slug}/${path}`;
  const named = (title: string | undefined, id: number | string, gone?: boolean) =>
    gone ? t("epics.page.gone", { id }) : <><Box component="span" dir="ltr">#{id}</Box> <Box component="span" dir="auto">{title}</Box></>;

  const issues: Row[] = epic.issues.map((i) => ({
    id: i.key,
    progress: i.progress,
    name: <Link component={RouterLink} to={issuePath(i.key, i.story ? "story" : "issue")} data-testid={`epic-issue-${i.key}-link`}>
      <Box component="span" dir="ltr">{i.key}</Box> <Box component="span" dir="auto">{i.summary}</Box>
    </Link>,
    detail: (
      <Stack sx={{ gap: 0.5 }}>
        <Stack direction="row" sx={{ gap: 1, alignItems: "center", flexWrap: "wrap" }}>
          <IssueStatusChip status={i.status} testId={`epic-issue-${i.key}-status`} />
          {i.story && i.story_state !== undefined && i.story_state !== "" && (
            <Typography variant="caption" sx={{ color: "text.secondary" }}>{t("epics.page.storyState", { state: t(`story.state.${i.story_state}`, { defaultValue: i.story_state }) })}</Typography>
          )}
        </Stack>
        {(i.features ?? []).length > 0 && (
          <Box component="ul" sx={{ m: 0, paddingInlineStart: 3 }} aria-label={t("epics.page.features")} data-testid={`epic-issue-${i.key}-features`}>
            {(i.features ?? []).map((f) => (
              <li key={f.key}>
                <Typography variant="body2">
                  <Link component={RouterLink} to={issuePath(f.key, "issue")} dir="ltr">{f.key}</Link> <Box component="span" dir="auto">{f.summary}</Box>
                  {" · "}{f.state !== "" ? t(`story.feature.${f.state}`, { defaultValue: f.state }) : f.status}
                </Typography>
              </li>
            ))}
          </Box>
        )}
      </Stack>
    ),
  }));
  const ideas: Row[] = epic.ideas.map((i) => ({
    id: String(i.link),
    progress: i.progress,
    name: i.gone ? named(undefined, i.id, true) : <Link component={RouterLink} to={page(`ideas?idea=${i.id}`)} data-testid={`epic-idea-${i.id}-link`}>{named(i.title, i.id)}</Link>,
    detail: i.gone ? undefined : (
      <Stack sx={{ gap: 0.5 }}>
        <Typography variant="caption" sx={{ color: "text.secondary" }}>
          {t(`ideas.status.${i.status}`, { defaultValue: i.status })}
          {(i.answered_questions ?? 0) > 0 && <> · {t("epics.page.answered", { count: i.answered_questions })}</>}
        </Typography>
        {(i.open_questions ?? []).length > 0 && (
          <Box data-testid={`epic-idea-${i.id}-questions`}>
            <Typography variant="caption" sx={{ color: "text.secondary" }}>{t("epics.page.openQuestions")}</Typography>
            <Box component="ul" sx={{ m: 0, paddingInlineStart: 3 }}>
              {(i.open_questions ?? []).map((q) => <li key={q.number}><Typography variant="body2" dir="auto">{q.number}. {q.text}</Typography></li>)}
            </Box>
          </Box>
        )}
      </Stack>
    ),
    unlink: { kind: "idea", target: i.id, what: t("epics.kind.idea") },
  }));
  const thing = (kind: "item" | "request", path: string) => (r: (typeof epic.items)[number]): Row => ({
    id: String(r.link),
    progress: r.progress,
    name: r.gone ? named(undefined, r.id, true) : <Link component={RouterLink} to={page(`backlog?${path}=${r.id}`)} data-testid={`epic-${kind}-${r.id}-link`}>{named(r.title, r.id)}</Link>,
    detail: r.gone ? undefined : (
      <Typography variant="caption" sx={{ color: "text.secondary" }}>
        {t(kind === "item" ? `backlog.status.${r.status}` : `backlog.requestStatus.${r.status}`, { defaultValue: r.status })}
        {(r.issues ?? []).length > 0 && <> · <Box component="span" dir="ltr">{(r.issues ?? []).map((i) => i.key).join(", ")}</Box></>}
      </Typography>
    ),
    unlink: { kind, target: r.id, what: t(`epics.kind.${kind}`) },
  });
  const jobs: Row[] = epic.jobs.map((j) => ({
    id: String(j.link),
    progress: j.progress,
    name: j.gone ? named(undefined, j.id, true) : <Link component={RouterLink} to={page(`jobs/${j.id}`)} data-testid={`epic-job-${j.id}-link`}>{named(j.title, j.id)}</Link>,
    detail: j.gone ? undefined : <Typography variant="caption" sx={{ color: "text.secondary" }}>{t(`jobs.states.${j.state}`, { defaultValue: j.state })}</Typography>,
    unlink: { kind: "job", target: j.id, what: t("epics.kind.job") },
  }));
  const refs = epic.refs.map((r) => (
    <Stack component="li" key={r.link} direction="row" sx={{ alignItems: "center", gap: 0.5 }} data-testid={`epic-ref-${r.link}`}>
      {/^https?:\/\//.test(r.ref)
        ? <Link href={r.ref} target="_blank" rel="noreferrer" dir="ltr" variant="body2">{r.ref}</Link>
        : <Box component="code" dir="ltr" sx={{ fontFamily: "monospace" }}>{r.ref}</Box>}
      {staff && (
        <IconAction label={t("epics.page.unlink", { what: r.ref })} disabled={busy} onClick={() => unlink("ref", r.ref)} testId={`epic-ref-${r.link}-unlink`}>
          <LinkOffRoundedIcon fontSize="small" />
        </IconAction>
      )}
    </Stack>
  ));

  return (
    <Box sx={{ display: "flex", flexDirection: "column", gap: 2, minHeight: 0 }}>
      <ScreenHeader
        title={t("epics.page.title", { key })}
        subtitle={<span dir="auto" data-testid="epic-summary">{epic.summary}</span>}
        actions={
          <Stack direction="row" sx={{ gap: 1, alignItems: "center", flexWrap: "wrap" }}>
            <IssueStatusChip status={epic.status} testId="epic-status" />
            <StateBadge state={PROGRESS_BADGE[epic.total.left > 0 ? "left" : epic.total.unknown > 0 ? "unknown" : "done"]}
              label={total(epic.total)} testId="epic-total" />
          </Stack>
        }
      />
      <SignInHint text={t("epics.signIn")} testId="epic-sign-in-hint" />
      {refused !== null && (
        <InlineAlert severity="error" title={t("epics.refused")} testId="epic-refused"><span dir="auto">{refused}</span></InlineAlert>
      )}
      <JiraSection epicKey={key} />

      <KindSection title={t("epics.kinds.issues")} counts={epic.counts.issues} rows={issues} total={total} testId="epic-issues" />
      <KindSection title={t("epics.kinds.ideas")} counts={epic.counts.ideas} rows={ideas} total={total} staff={staff} busy={busy} onUnlink={unlink} testId="epic-ideas"
        extra={epic.counts.decisions.done + epic.counts.decisions.left > 0
          ? <Typography variant="caption" sx={{ color: "text.secondary" }} data-testid="epic-decisions">{t("epics.kinds.decisions")}: {total(epic.counts.decisions)}</Typography>
          : undefined} />
      <KindSection title={t("epics.kinds.items")} counts={epic.counts.items} rows={epic.items.map(thing("item", "item"))} total={total} staff={staff} busy={busy} onUnlink={unlink} testId="epic-items" />
      <KindSection title={t("epics.kinds.requests")} counts={epic.counts.requests} rows={epic.requests.map(thing("request", "request"))} total={total} staff={staff} busy={busy} onUnlink={unlink} testId="epic-requests" />
      <KindSection title={t("epics.kinds.jobs")} counts={epic.counts.jobs} rows={jobs} total={total} staff={staff} busy={busy} onUnlink={unlink} testId="epic-jobs" />
      <Box data-testid="epic-refs">
        <Typography variant="subtitle2" component="h2">{t("epics.kinds.refs")}</Typography>
        {refs.length === 0
          ? <Typography variant="body2" sx={{ color: "text.secondary" }}>{t("epics.page.empty")}</Typography>
          : <Box component="ul" sx={{ m: 0, paddingInlineStart: 3 }}>{refs}</Box>}
      </Box>
      {staff && <LinkForm busy={busy} onLink={(kind, target) => act(() => linkToEpic(key, kind, target))} />}
    </Box>
  );
}

/** The epic as Jira holds it now: its description, read live (the read model keeps none). */
function JiraSection({ epicKey }: { epicKey: string }) {
  const { t } = useTranslation();
  const loaded = useLoad(() => getEpicJira(epicKey), `epic-jira:${epicKey}`);
  return (
    <Paper variant="outlined" sx={{ p: 2, display: "flex", flexDirection: "column", gap: 1 }} data-testid="epic-jira">
      <Stack direction="row" sx={{ gap: 1, alignItems: "center" }}>
        <Typography variant="subtitle2" component="h2">{t("epics.page.jira")}</Typography>
        <Box sx={{ flexGrow: 1 }} />
        {loaded.data !== undefined && loaded.data.url !== "" && (
          <Link href={loaded.data.url} target="_blank" rel="noreferrer" variant="body2" data-testid="epic-jira-link">{t("epics.page.openInJira")}</Link>
        )}
      </Stack>
      {loaded.loading && loaded.data === undefined && <LoadingLine testId="epic-jira-loading">{t("epics.page.jiraLoading")}</LoadingLine>}
      {loaded.error !== undefined && <InlineAlert severity="warning" testId="epic-jira-error">{t("epics.page.jiraError")}</InlineAlert>}
      {loaded.data !== undefined && (loaded.data.description.trim() === ""
        ? <Typography variant="body2" sx={{ color: "text.secondary" }}>{t("epics.page.noDescription")}</Typography>
        : <MarkdownText markdown={loaded.data.description} headingOffset={3} dense testId="epic-description" />)}
    </Paper>
  );
}

type KindProps = {
  title: string;
  counts: ProgressCounts;
  rows: Row[];
  total: (c: ProgressCounts) => string;
  staff?: boolean;
  busy?: boolean;
  onUnlink?: (kind: EpicLinkKind, target: string | number) => void;
  extra?: ReactNode;
  testId: string;
};

/** One kind in one place: its done and left, then each row with its progress, its page and, for staff, its unlink. */
function KindSection({ title, counts, rows, total, staff = false, busy = false, onUnlink, extra, testId }: KindProps) {
  const { t } = useTranslation();
  return (
    <Box data-testid={testId}>
      <Stack direction="row" sx={{ gap: 1, alignItems: "baseline", flexWrap: "wrap" }}>
        <Typography variant="subtitle2" component="h2">{title}</Typography>
        {rows.length > 0 && <Typography variant="caption" sx={{ color: "text.secondary" }} data-testid={`${testId}-counts`}>{total(counts)}</Typography>}
        {extra}
      </Stack>
      {rows.length === 0 ? (
        <Typography variant="body2" sx={{ color: "text.secondary" }}>{t("epics.page.empty")}</Typography>
      ) : (
        <Box component="ul" sx={{ m: 0, p: 0, listStyle: "none", display: "flex", flexDirection: "column", gap: 1, mt: 0.5 }}>
          {rows.map((r) => (
            <Box component="li" key={r.id} sx={{ display: "flex", gap: 1, alignItems: "flex-start" }} data-testid={`${testId}-row-${r.id}`}>
              <StateBadge state={PROGRESS_BADGE[r.progress]} label={t(`epics.progress.${r.progress}`)} variant="text" size="small" testId={`${testId}-row-${r.id}-progress`} />
              <Box sx={{ minWidth: 0, flexGrow: 1 }}>
                <Typography variant="body2" sx={{ overflowWrap: "anywhere" }}>{r.name}</Typography>
                {r.detail}
              </Box>
              {staff && r.unlink !== undefined && onUnlink !== undefined && (
                <IconAction label={t("epics.page.unlink", { what: r.unlink.what })} disabled={busy}
                  onClick={() => onUnlink(r.unlink!.kind, r.unlink!.target)} testId={`${testId}-row-${r.id}-unlink`}>
                  <LinkOffRoundedIcon fontSize="small" />
                </IconAction>
              )}
            </Box>
          ))}
        </Box>
      )}
    </Box>
  );
}

/** Link a thing by its kind and id (one on another epic moves), or a ref by its doc path or URL. */
function LinkForm({ busy, onLink }: { busy: boolean; onLink: (kind: EpicLinkKind, target: string) => Promise<boolean> }) {
  const { t } = useTranslation();
  const [kind, setKind] = useState<EpicLinkKind>("idea");
  const [target, setTarget] = useState("");
  const valid = kind === "ref" ? target.trim() !== "" : /^\d+$/.test(target.trim());
  return (
    <Box data-testid="epic-link-form">
      <Typography variant="subtitle2" component="h2">{t("epics.page.link")}</Typography>
      <Stack direction="row" sx={{ gap: 1, alignItems: "center", flexWrap: "wrap", mt: 1 }}>
        <Box sx={{ minWidth: 160 }}>
          <SelectField label={t("epics.page.kind")} value={kind} onChange={(v) => setKind(v as EpicLinkKind)}
            options={LINK_KINDS.map((k) => ({ value: k, label: t(`epics.kind.${k}`) }))} fullWidth testId="epic-link-kind" />
        </Box>
        <Box sx={{ minWidth: 260, flexGrow: 1 }}>
          <TextInputField label={t("epics.page.target")} value={target} onChange={setTarget} dir="ltr" testId="epic-link-target" />
        </Box>
        <Button size="small" variant="contained" disabled={busy || !valid}
          onClick={() => void onLink(kind, target.trim()).then((done) => { if (done) setTarget(""); })} data-testid="epic-link-add">
          {t("epics.page.linkButton")}
        </Button>
      </Stack>
    </Box>
  );
}
