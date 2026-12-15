import { useEffect, useState } from "react";
import { Link as RouterLink, useParams } from "react-router";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Chip from "@mui/material/Chip";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import ArrowBackRoundedIcon from "@mui/icons-material/ArrowBackRounded";
import { useTheme } from "@mui/material/styles";

import { ApiError, refusalText } from "../../api/client";
import { isActivity, type AppEvent } from "../../api/events";
import type { MergeScreen } from "../../api/types";
import { getMergeScreen, mergeScreenAction, refreshConflicts } from "../../api/workspace";
import { ConfirmDialog } from "../../design-system/components/dialogs";
import { InlineAlert } from "../../design-system/components/feedback";
import { LoadingLine } from "../../design-system/components/states";
import { useIsStaff } from "../auth/AuthProvider";
import { usePageTitle } from "../main/pageTitle";
import { useUnsavedWorkGuard } from "../main/unsavedWork";
import InstanceCopyHint from "../shared/InstanceCopyHint";
import ScreenHeader from "../shared/ScreenHeader";
import SignInHint from "../shared/SignInHint";
import { useEventRefresh } from "../shared/useEventRefresh";
import MergeFilePanel from "./MergeFilePanel";

type Action = "open" | "again" | "save" | "abandon" | "machine" | "refresh";
type Picked = { repo: string; path: string };
const fileKey = (f: Picked) => `${f.repo}:${f.path}`;

/** An event of this screen's instance (`instance.*`, its row's) or of its issue's resolutions (`resolution.*`): the
 * conflict the screen resolves moved (a resolution started, pushed, reviewed or abandoned elsewhere; the worktree read
 * again). */
const aboutMerge = (slug: string, instanceId: number, issueKey: string) => (event: AppEvent) =>
  !isActivity(event) && (
    (event.type.startsWith("instance.") && event.subject_type === "Instance" && event.subject_id === instanceId)
    || (event.type.startsWith("resolution.") && issueKey !== "" && event.issue_key === issueKey && event.project_slug === slug));

/**
 * `/projects/:slug/instances/:instanceId/merge` — **the three-way merge screen** (JSW-34): "Resolve it myself" on a
 * merge-conflict pause's card. Start the merge: the server merges the base in the issue's worktree, the executor's way,
 * and stops at the conflict. Then each conflicted file, per repo (a member's in its own folder), shows base, ours and
 * theirs and a result to edit (`MergeFilePanel`). Saving the merge commits it in the worktree and pushes it; the plugin's
 * story machine (`repos.sh next`) then stops reading `conflict`, the resolution review runs and the flow resumes (JSW-33). Abandon aborts the
 * merge, so the worktree is never left mid-merge. Every action is staff's, on the app that may act on the worktree.
 */
export default function MergeScreenMain() {
  const { t } = useTranslation();
  const theme = useTheme();
  const { slug = "", instanceId = "" } = useParams();
  const id = Number(instanceId);
  const staff = useIsStaff();
  const [state, setState] = useState<MergeScreen | null>(null);
  const [loadError, setLoadError] = useState<unknown>(null);
  const [busy, setBusy] = useState<Action | null>(null);
  const [refused, setRefused] = useState<string | null>(null);
  const [picked, setPicked] = useState<Picked | null>(null);
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [versions, setVersions] = useState<Record<string, number>>({});
  const [abandoning, setAbandoning] = useState(false);
  usePageTitle(state?.issue_key || undefined);
  useUnsavedWorkGuard(Object.keys(drafts).length > 0);

  useEffect(() => {
    let live = true;
    getMergeScreen(slug, id).then(
      (data) => live && setState(data),
      (cause: unknown) => live && setLoadError(cause),
    );
    return () => {
      live = false;
    };
  }, [slug, id]);

  // Live (JSW-67): the human resolving here sees the pause move as it does elsewhere. The files' contents and the drafts
  // stay as they are: only the screen's state is read again.
  useEventRefresh(aboutMerge(slug, id, state?.issue_key ?? ""), () => {
    getMergeScreen(slug, id).then(setState, () => undefined);
  });

  const files = (state?.repos ?? []).flatMap((r) => r.files.map((f) => ({ repo: r.repo, ...f })));
  const shown = picked !== null && files.some((f) => fileKey(f) === fileKey(picked)) ? picked : files.find((f) => !f.resolved) ?? files[0] ?? null;

  const act = async (action: Action) => {
    setBusy(action);
    setRefused(null);
    try {
      if (action === "machine") {
        // Pushed, but the machine wasn't read after it (it failed, or couldn't be read): the card's Refresh reads it, and
        // its lift turns the session into its resolution review.
        await refreshConflicts(slug, id);
        setState(await getMergeScreen(slug, id));
      } else if (action === "refresh") {
        // Read again what the worktree has now: a file resolved there by hand (its panel's command) reads resolved.
        setState(await getMergeScreen(slug, id));
      } else {
        setState(await mergeScreenAction(slug, id, action));
      }
      if (action === "abandon") setDrafts({});
      // Every file is read again, the one shown too (a file never saved has no version yet).
      setVersions((v) => Object.fromEntries([...new Set([...Object.keys(v), ...files.map(fileKey)])].map((k) => [k, (v[k] ?? 0) + 1])));
    } catch (cause) {
      const body = cause instanceof ApiError ? (cause.body as { state?: MergeScreen } | null) : null;
      if (body?.state !== undefined) setState(body.state);
      setRefused(refusalText(cause));
    } finally {
      setBusy(null);
      setAbandoning(false);
    }
  };
  const stepFile = (step: 1 | -1) => {
    if (shown === null || files.length < 2) return;
    const at = files.findIndex((f) => fileKey(f) === fileKey(shown));
    setPicked(files[(at + step + files.length) % files.length]);
  };

  // The arrow points back: left in English, right in Hebrew.
  const BackIcon = <ArrowBackRoundedIcon sx={{ transform: theme.direction === "rtl" ? "scaleX(-1)" : undefined }} />;
  const back = state !== null && state.issue_key !== "" && (
    <Button component={RouterLink} to={`/issues/${state.issue_key}/landing`} startIcon={BackIcon} data-testid="merge-screen-back">
      {t("mergeScreen.back")}
    </Button>
  );

  if (state === null && loadError === null) return <LoadingLine testId="merge-screen-loading">{t("mergeScreen.loading")}</LoadingLine>;
  if (state === null) {
    return (
      <InlineAlert severity="error" title={t("mergeScreen.loadError")} testId="merge-screen-load-error">
        <span dir="auto">{refusalText(loadError)}</span>
      </InlineAlert>
    );
  }

  const acts = staff && state.read_only === "";
  const session = state.session;
  const res = state.merge.resolution;
  const dirty = Object.keys(drafts).length > 0;
  // Saved and pushed: the machine lifted the pause, and the session is now its resolution review.
  const done = session === null && res !== null && res.screen && (res.status === "reviewing" || res.status === "approved");

  return (
    <Stack sx={{ gap: 2 }} data-testid="merge-screen">
      <Box>{back}</Box>
      <ScreenHeader
        title={t("mergeScreen.title", { key: state.issue_key })}
        subtitle={
          <>
            {t("mergeScreen.subtitle")} <span dir="ltr">{state.branch}</span>
          </>
        }
      />
      <InstanceCopyHint reason={state.read_only} testId="merge-screen-copy" />
      <SignInHint text={t("mergeScreen.signIn")} testId="merge-screen-sign-in" />
      <Typography variant="body2" sx={{ color: "text.secondary" }}>
        {t("mergeScreen.worktree")} <Box component="span" dir="ltr" sx={{ fontFamily: "monospace" }} data-testid="merge-screen-worktree">{state.worktree}</Box>
      </Typography>

      {done && res !== null && (
        <InlineAlert severity="success" title={t("mergeScreen.pushedTitle")} testId="merge-screen-done">
          {res.review_run !== null ? t("mergeScreen.reviewRuns", { run: res.review_run.id }) : t("mergeScreen.reviewWaits")}
        </InlineAlert>
      )}

      {session === null && !done && (
        <Stack sx={{ gap: 1 }} data-testid="merge-screen-start">
          <Typography>{state.merge.conflict ? t("mergeScreen.intro") : t("mergeScreen.notPaused")}</Typography>
          {state.merge.reason !== "" && <Typography variant="body2" dir="ltr" data-testid="merge-screen-reason">{state.merge.reason}</Typography>}
          {/* Abandoned: what it left (a repo kept at a merge its push put on origin already, F4). */}
          {res !== null && res.screen && res.status === "abandoned" && res.error !== "" && (
            <InlineAlert severity="info" title={t("mergeScreen.abandoned")} testId="merge-screen-abandoned">
              <span dir="auto">{res.error}</span>
            </InlineAlert>
          )}
          {state.refusal !== "" && (
            <InlineAlert severity="info" title={t("mergeScreen.cantNow")} testId="merge-screen-refusal">
              <span dir="auto">{state.refusal}</span>
            </InlineAlert>
          )}
          <Box>
            <Button variant="contained" disabled={!acts || busy !== null || state.refusal !== ""} onClick={() => void act("open")} data-testid="merge-screen-open">
              {busy === "open" ? t("mergeScreen.opening") : t("mergeScreen.open")}
            </Button>
          </Box>
        </Stack>
      )}

      {session !== null && (
        <>
          {state.error !== "" && (
            <InlineAlert severity="warning" title={t("mergeScreen.problem")} testId="merge-screen-error">
              <span dir="auto">{state.error}</span>
            </InlineAlert>
          )}
          <Typography variant="body2" data-testid="merge-screen-session">
            {t("mergeScreen.session", { by: session.started_by || "—", count: state.unresolved })}
          </Typography>
          <Box sx={{ display: "grid", gap: 2, gridTemplateColumns: { xs: "minmax(0, 1fr)", md: "minmax(12rem, 16rem) minmax(0, 1fr)" } }}>
            <Box component="nav" aria-label={t("mergeScreen.filesLabel")} data-testid="merge-screen-files">
              {state.repos.map((repo) => (
                <Stack key={repo.repo} sx={{ gap: 0.5, mb: 1.5 }} data-testid={`merge-screen-repo-${repo.repo}`}>
                  <Typography variant="subtitle2" component="h2">
                    {repo.repo === "." ? t("mergeScreen.inRoot", { base: repo.base }) : t("mergeScreen.inRepo", { repo: repo.repo, base: repo.base })}
                  </Typography>
                  {repo.waiting && <Typography variant="body2" sx={{ color: "text.secondary" }}>{t("mergeScreen.waiting")}</Typography>}
                  {repo.committed !== "" && !repo.merging && (
                    <Typography variant="body2" sx={{ color: "text.secondary" }}>
                      {t("mergeScreen.committed")} <span dir="ltr">{repo.committed.slice(0, 7)}</span>
                    </Typography>
                  )}
                  {repo.files.map((f) => {
                    const key = fileKey({ repo: repo.repo, path: f.path });
                    const current = shown !== null && fileKey(shown) === key;
                    return (
                      <Button
                        key={key}
                        size="small"
                        variant={current ? "contained" : "text"}
                        aria-current={current ? "true" : undefined}
                        onClick={() => setPicked({ repo: repo.repo, path: f.path })}
                        sx={{ justifyContent: "flex-start", textTransform: "none", gap: 1 }}
                        data-testid={`merge-screen-file-${key}`}
                      >
                        <Box component="span" dir="ltr" sx={{ fontFamily: "monospace", overflowWrap: "anywhere", textAlign: "start" }}>{f.path}</Box>
                        <Chip
                          size="small"
                          // Filled on the current file's contained button: an outlined chip there has no contrast.
                          variant={current ? "filled" : "outlined"}
                          color={drafts[key] !== undefined ? "warning" : f.resolved ? "success" : f.kind === "text" ? "default" : "warning"}
                          label={drafts[key] !== undefined ? t("mergeScreen.edited") : f.resolved ? t("mergeScreen.resolved") : f.kind === "text" ? t("mergeScreen.toResolve") : t("mergeScreen.inWorktree")}
                        />
                      </Button>
                    );
                  })}
                </Stack>
              ))}
            </Box>
            <Box sx={{ minWidth: 0 }}>
              {shown !== null ? (
                <MergeFilePanel
                  key={fileKey(shown)}
                  slug={slug}
                  instanceId={id}
                  repo={shown.repo}
                  path={shown.path}
                  acts={acts}
                  merging={state.repos.find((r) => r.repo === shown.repo)?.merging ?? false}
                  draft={drafts[fileKey(shown)]}
                  onDraft={(text) =>
                    setDrafts((d) => {
                      const { [fileKey(shown)]: _, ...rest } = d;
                      return text === undefined ? rest : { ...rest, [fileKey(shown)]: text };
                    })
                  }
                  onSaved={(next) => {
                    setState(next);
                    setVersions((v) => ({ ...v, [fileKey(shown)]: (v[fileKey(shown)] ?? 0) + 1 }));
                    const after = next.repos.flatMap((r) => r.files.map((f) => ({ repo: r.repo, ...f }))).find((f) => !f.resolved);
                    if (after !== undefined) setPicked(after);
                  }}
                  onStepFile={stepFile}
                  version={versions[fileKey(shown)] ?? 0}
                  onRefresh={() => void act("refresh")}
                  refreshing={busy === "refresh"}
                  testId="merge-file"
                />
              ) : (
                <Typography data-testid="merge-screen-no-files">{t("mergeScreen.noFiles")}</Typography>
              )}
            </Box>
          </Box>
          <Stack direction="row" sx={{ gap: 1, flexWrap: "wrap", alignItems: "center" }}>
            {state.pushed && !state.can_save ? (
              <>
                <Button variant="contained" disabled={!acts || busy !== null} onClick={() => void act("machine")} data-testid="merge-screen-machine">
                  {t("mergeScreen.readMachine")}
                </Button>
                <Button variant="outlined" disabled={!acts || busy !== null} onClick={() => void act("again")} data-testid="merge-screen-again">
                  {t("mergeScreen.again")}
                </Button>
              </>
            ) : (
              <Button variant="contained" disabled={!acts || busy !== null || !state.can_save || dirty} onClick={() => void act("save")} data-testid="merge-screen-save">
                {busy === "save" ? t("mergeScreen.saving") : t("mergeScreen.save")}
              </Button>
            )}
            <Button variant="outlined" disabled={busy !== null} onClick={() => void act("refresh")} data-testid="merge-screen-refresh">
              {busy === "refresh" ? t("mergeScreen.refreshing") : t("mergeScreen.refresh")}
            </Button>
            <Button variant="outlined" color="error" disabled={!acts || busy !== null} onClick={() => setAbandoning(true)} data-testid="merge-screen-abandon">
              {t("mergeScreen.abandon")}
            </Button>
            <Typography variant="body2" sx={{ color: "text.secondary" }} data-testid="merge-screen-save-hint">
              {dirty ? t("mergeScreen.saveFilesFirst") : state.can_save ? t("mergeScreen.saveHint") : t("mergeScreen.unresolved", { count: state.unresolved })}
            </Typography>
          </Stack>
        </>
      )}

      {refused !== null && (
        <InlineAlert severity="error" title={t("mergeScreen.refused")} testId="merge-screen-refused">
          <span dir="auto">{refused}</span>
        </InlineAlert>
      )}
      <ConfirmDialog
        open={abandoning}
        onClose={() => setAbandoning(false)}
        onConfirm={() => void act("abandon")}
        title={t("mergeScreen.abandonTitle")}
        message={t("mergeScreen.abandonMessage")}
        confirmLabel={t("mergeScreen.abandon")}
        cancelLabel={t("mergeScreen.keep")}
        tone="destructive"
        busy={busy === "abandon"}
        testId="merge-screen-abandon-dialog"
      />
    </Stack>
  );
}
