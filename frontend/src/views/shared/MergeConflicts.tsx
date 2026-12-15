import { useState, type ReactNode } from "react";
import { Link as RouterLink } from "react-router";
import { useTranslation } from "react-i18next";
import type { TFunction } from "i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Chip from "@mui/material/Chip";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import SmartToyRoundedIcon from "@mui/icons-material/SmartToyRounded";
import SyncRoundedIcon from "@mui/icons-material/SyncRounded";

import { refusalText } from "../../api/client";
import type { Grant, MergeConflicts, Resolution } from "../../api/types";
import { refreshConflicts, requestResolution } from "../../api/workspace";
import { InlineAlert, StateBadge } from "../../design-system/components/feedback";

const repoName = (repo: string, root: string) => (repo === "." ? root : repo);

/** "Conflicts with <KEY> in <repo>"; the root has its own sentence (a language may not glue a preposition to it). */
const pairLabel = (t: TFunction, pair: MergeConflicts["pairs"][number]) =>
  pair.repo === "."
    ? t("mergeConflicts.pairRoot", { key: pair.key || pair.branch })
    : t("mergeConflicts.pair", { key: pair.key || pair.branch, repo: pair.repo });

/**
 * **A row's merge-conflict badges** (JSW-32): "Paused: merge conflict" when the plugin's story machine last read `conflict`, and
 * one "Conflicts with <KEY> in <repo>" per other issue in flight whose branch this one's conflicts with (on both
 * issues: each is checked against the other). Nothing when there is neither.
 */
export function MergeConflictBadges({ merge, testId }: { merge: MergeConflicts | null; testId: string }) {
  const { t } = useTranslation();
  if (merge === null) return null;
  return (
    <>
      {merge.paused && (
        <StateBadge state="failed" label={t("mergeConflicts.paused")} size="small" testId={`${testId}-paused`} />
      )}
      {merge.pairs.map((pair) => (
        <StateBadge
          key={`${pair.key || pair.branch}:${pair.repo}`}
          state="waiting"
          label={pairLabel(t, pair)}
          size="small"
          testId={`${testId}-pair-${pair.key || pair.branch}`}
        />
      ))}
    </>
  );
}

type CardProps = {
  slug: string;
  instanceId: number;
  merge: MergeConflicts;
  /** Staff on the app that may act on this worktree: Refresh and the question's answers are offered enabled. */
  acts: boolean;
  when: (v: string) => string;
  onChanged: () => void;
  testId: string;
};

/** `"<repo>:<path>"` → its parts (repo `.` = the root). */
const splitFirst = (value: string): [string, string] => {
  const at = value.indexOf(":");
  return at < 0 ? ["", value] : [value.slice(0, at), value.slice(at + 1)];
};

/** A machine word in a sentence: always left to right. */
const Ltr = ({ children, testId }: { children: ReactNode; testId?: string }) => (
  <Box component="span" dir="ltr" sx={{ fontFamily: "monospace" }} data-testid={testId}>{children}</Box>
);

/** "granted at the project level by ada, 28 Nov 2026, 10:00": who set a grant, and when. */
const grantLine = (t: TFunction, grant: Grant, when: (v: string) => string) =>
  t("mergeConflicts.grantBy", { level: t(`grants.level.${grant.level}`), by: grant.set_by, when: when(grant.set_at) });

/**
 * **The merge-conflict card** (JSW-32, JSW-33). A paused issue says so, with the machine's reason and the repos and files
 * that conflict with their base (a file the plugin marks sensitive, or one a mechanical recipe resolves, tagged as such),
 * then **asks**: "Resolve it myself" opens the three-way merge screen (JSW-34), where the app merges, the user resolves
 * each file and the app commits and pushes; "Or in its worktree" shows the way out by hand outside the app (merge the
 * base in the worktree, resolve, push, Refresh, which reads `repos.sh conflicts` and `repos.sh next` again). While someone is
 * resolving it on the screen, the card says so and links there. "Let the agent resolve it" runs the executor in resolve mode,
 * "…and for the rest of this issue" also sets the issue's grant. A grant answers the question ahead of time (the
 * resolver has then started already, and the card says which grant started it); a sensitive path always asks.
 * After the resolution, by the agent or by hand, its review runs: the issue stays paused meanwhile, and after one that
 * wasn't approved, until it is reviewed again. Another issue's branch this one conflicts with is a warning, not a pause.
 * A check that couldn't be read says so.
 */
export function MergeConflictCard({ slug, instanceId, merge, acts, when, onChanged, testId }: CardProps) {
  const { t } = useTranslation();
  const [busy, setBusy] = useState(false);
  const [refused, setRefused] = useState<string | null>(null);
  const [byHand, setByHand] = useState(false);
  const unread = merge.error !== "" || merge.errors.length > 0;
  const res = merge.resolution;
  const underWay = res !== null && (res.status === "resolving" || res.status === "reviewing");
  // The question is open: the machine reads conflict, and nothing resolves it yet.
  const asking = merge.conflict && !underWay;
  const approvedNote = res !== null && res.status === "approved" && !merge.paused;
  if (!merge.paused && merge.pairs.length === 0 && !unread && !approvedNote) return null;
  const root = t("mergeConflicts.root");
  const screenPath = `/projects/${slug}/instances/${instanceId}/merge`;

  const act = async (call: () => Promise<unknown>) => {
    setBusy(true);
    setRefused(null);
    try {
      await call();
      onChanged();
    } catch (cause) {
      setRefused(refusalText(cause));
    } finally {
      setBusy(false);
    }
  };

  const refreshButton = (
    <Button size="small" startIcon={<SyncRoundedIcon />} disabled={!acts || busy} onClick={() => void act(() => refreshConflicts(slug, instanceId))} data-testid={`${testId}-refresh`}>
      {t("mergeConflicts.refresh")}
    </Button>
  );
  const grant = merge.grant;
  const severity = underWay ? "info" : "error";

  return (
    <Stack sx={{ gap: 1 }} data-testid={testId}>
      {merge.paused && (
        <InlineAlert severity={severity} title={t("mergeConflicts.paused")} testId={`${testId}-paused`}>
          <Stack component="span" sx={{ gap: 0.5 }}>
            {merge.reason !== "" && <span dir={merge.conflict ? "ltr" : "auto"} data-testid={`${testId}-reason`}>{merge.reason}</span>}
            {merge.base.map((row) => (
              <Stack component="span" key={`${row.repo}:${row.against}`} sx={{ gap: 0.5 }} data-testid={`${testId}-base-${row.repo}`}>
                <span>
                  {row.repo === "." ? t("mergeConflicts.inRoot", { against: row.against }) : t("mergeConflicts.inRepo", { repo: row.repo, against: row.against })}{" "}
                  <span dir="ltr">{row.files.join(", ")}</span>
                </span>
                {(row.sensitive.length > 0 || row.recipes.length > 0) && (
                  <Stack component="span" direction="row" sx={{ gap: 0.5, flexWrap: "wrap" }}>
                    {row.sensitive.map((path) => (
                      <Chip
                        key={`s:${path}`}
                        size="small"
                        color="warning"
                        variant="outlined"
                        label={<>{t("mergeConflicts.sensitiveTag")} <Ltr>{path}</Ltr></>}
                        data-testid={`${testId}-base-${row.repo}-sensitive-${path}`}
                      />
                    ))}
                    {row.recipes.map((value) => {
                      const [recipe, path] = splitFirst(value);
                      return (
                        <Chip
                          key={`r:${value}`}
                          size="small"
                          variant="outlined"
                          label={<>{recipe === "gitlink" || recipe === "migration-number" ? t(`mergeConflicts.recipe.${recipe}`) : <Ltr>{recipe}</Ltr>} <Ltr>{path}</Ltr></>}
                          data-testid={`${testId}-base-${row.repo}-recipe-${path}`}
                        />
                      );
                    })}
                  </Stack>
                )}
              </Stack>
            ))}
            {res !== null && underWay && <ResolutionState res={res} when={when} screenPath={screenPath} testId={`${testId}-resolution`} />}
            {res !== null && res.status === "failed" && (
              <span data-testid={`${testId}-failed`}>
                {t("mergeConflicts.failed")} <span dir="auto">{res.error || t("mergeConflicts.noReason")}</span>
              </span>
            )}
            {res !== null && res.status === "failed" && !merge.conflict && (
              <Stack component="span" direction="row" sx={{ gap: 1, flexWrap: "wrap", alignItems: "center" }}>
                <span>{t("mergeConflicts.failedIntro")}</span>
                <Button
                  size="small"
                  variant="contained"
                  disabled={!acts || busy}
                  onClick={() => void act(() => requestResolution(slug, instanceId, { action: "review" }))}
                  data-testid={`${testId}-review-again`}
                >
                  {t("mergeConflicts.reviewAgain")}
                </Button>
                {refreshButton}
              </Stack>
            )}
            {asking && merge.sensitive.length > 0 && (
              <span data-testid={`${testId}-sensitive`}>
                {t("mergeConflicts.sensitive")}{" "}
                {merge.sensitive.map((value, i) => {
                  const [repo, path] = splitFirst(value);
                  return (
                    <span key={value}>
                      {i > 0 && ", "}
                      <Ltr>{repo === "." || repo === "" ? path : `${repo}: ${path}`}</Ltr>
                    </span>
                  );
                })}
              </span>
            )}
            {asking && grant !== null && grant.state === "active" && (
              <span data-testid={`${testId}-grant`}>
                {grant.allow
                  ? merge.sensitive.length > 0
                    ? t("mergeConflicts.grantAllowsNotSensitive", { line: grantLine(t, grant, when) })
                    : t("mergeConflicts.grantAllows", { line: grantLine(t, grant, when) })
                  : t("mergeConflicts.grantDenies", { line: grantLine(t, grant, when) })}
              </span>
            )}
            {asking && (
              <Stack component="span" sx={{ gap: 0.5 }} data-testid={`${testId}-question`}>
                <strong>{t("mergeConflicts.question")}</strong>
                <Stack component="span" direction="row" sx={{ gap: 1, flexWrap: "wrap" }}>
                  <Button
                    size="small"
                    variant="outlined"
                    component={RouterLink}
                    to={screenPath}
                    data-testid={`${testId}-by-hand`}
                  >
                    {t("mergeConflicts.byHand")}
                  </Button>
                  <Button
                    size="small"
                    variant="contained"
                    startIcon={<SmartToyRoundedIcon />}
                    disabled={!acts || busy}
                    onClick={() => void act(() => requestResolution(slug, instanceId, { action: "agent" }))}
                    data-testid={`${testId}-agent`}
                  >
                    {t("mergeConflicts.agent")}
                  </Button>
                  <Button
                    size="small"
                    variant="outlined"
                    disabled={!acts || busy}
                    onClick={() => void act(() => requestResolution(slug, instanceId, { action: "agent", for_issue: true }))}
                    data-testid={`${testId}-agent-issue`}
                  >
                    {t("mergeConflicts.agentForIssue")}
                  </Button>
                  <Button size="small" aria-expanded={byHand} onClick={() => setByHand((v) => !v)} data-testid={`${testId}-worktree-way`}>
                    {t("mergeConflicts.byHandWorktree")}
                  </Button>
                </Stack>
              </Stack>
            )}
            {asking && byHand && (
              <Stack component="span" sx={{ gap: 0.5 }} data-testid={`${testId}-hand`}>
                <span>{t("mergeConflicts.pausedIntro")}</span>
                <span>
                  {t("mergeConflicts.worktree")}{" "}
                  <Ltr testId={`${testId}-worktree`}>{merge.worktree}</Ltr>
                </span>
                <span>{refreshButton}</span>
              </Stack>
            )}
          </Stack>
        </InlineAlert>
      )}
      {approvedNote && res !== null && (
        <Typography variant="body2" sx={{ color: "text.secondary" }} data-testid={`${testId}-approved`}>
          {res.review_run !== null ? t("mergeConflicts.approved", { run: res.review_run.id }) : t("mergeConflicts.approvedNoRun")}
        </Typography>
      )}
      {merge.pairs.length > 0 && (
        <InlineAlert severity="warning" title={t("mergeConflicts.pairTitle")} testId={`${testId}-pairs`}>
          <Stack component="span" sx={{ gap: 0.5 }}>
            {merge.pairs.map((pair) => (
              <span key={`${pair.key || pair.branch}:${pair.repo}`} data-testid={`${testId}-pair-${pair.key || pair.branch}`}>
                {pairLabel(t, pair)}:{" "}
                <span dir="ltr">{pair.files.join(", ")}</span>
              </span>
            ))}
            <span>{t("mergeConflicts.pairIntro")}</span>
            {!merge.paused && <span>{refreshButton}</span>}
          </Stack>
        </InlineAlert>
      )}
      {unread && (
        <InlineAlert severity="warning" title={t("mergeConflicts.checkError")} testId={`${testId}-error`}>
          <Stack component="span" sx={{ gap: 0.5 }}>
            {merge.error !== "" && <span dir="auto">{merge.error}</span>}
            {merge.errors.map((row) => (
              <span key={`${row.repo}:${row.against}`} dir="auto">{`${repoName(row.repo, root)} · ${row.against}: ${row.reason}`}</span>
            ))}
            {!merge.paused && merge.pairs.length === 0 && <span>{refreshButton}</span>}
          </Stack>
        </InlineAlert>
      )}
      {merge.checked_at !== null && (
        <Typography variant="caption" sx={{ color: "text.secondary" }} data-testid={`${testId}-checked`}>
          {t("mergeConflicts.checked", { when: when(merge.checked_at) })}
        </Typography>
      )}
      {refused !== null && (
        <InlineAlert severity="error" title={t("mergeConflicts.refused")} testId={`${testId}-refused`}>
          <span dir="auto">{refused}</span>
        </InlineAlert>
      )}
    </Stack>
  );
}

/** A resolution under way: the agent resolving (and who started it: a grant, or a user), or its review. */
function ResolutionState({ res, when, screenPath, testId }: { res: Resolution; when: (v: string) => string; screenPath: string; testId: string }) {
  const { t } = useTranslation();
  if (res.status === "resolving" && res.by === "hand") {  // on the merge screen (JSW-34)
    return (
      <Stack component="span" direction="row" sx={{ gap: 1, flexWrap: "wrap", alignItems: "center" }} data-testid={testId}>
        <span data-testid={`${testId}-state`}>{t("mergeConflicts.resolvingOnScreen", { by: res.started_by || "—" })}</span>
        <Button size="small" variant="outlined" component={RouterLink} to={screenPath} data-testid={`${testId}-open-screen`}>
          {t("mergeConflicts.openScreen")}
        </Button>
      </Stack>
    );
  }
  if (res.status === "resolving") {
    return (
      <Stack component="span" sx={{ gap: 0.5 }} data-testid={testId}>
        <span data-testid={`${testId}-state`}>
          {res.resolver_run !== null ? t("mergeConflicts.resolving", { run: res.resolver_run.id }) : t("mergeConflicts.resolvingNoRun")}
        </span>
        <span data-testid={`${testId}-by`}>
          {res.grant !== null
            ? t("mergeConflicts.startedByGrant", { line: grantLine(t, res.grant, when) })
            : t("mergeConflicts.startedBy", { by: res.started_by || "—" })}
        </span>
      </Stack>
    );
  }
  const run = res.review_run;
  return (
    <Stack component="span" sx={{ gap: 0.5 }} data-testid={testId}>
      <span data-testid={`${testId}-how`}>
        {res.by === "hand" && res.screen
          ? t("mergeConflicts.resolvedOnScreen", { by: res.started_by || "—" })
          : res.by === "hand"
          ? t("mergeConflicts.resolvedByHand")
          : res.resolver_run !== null
            ? t("mergeConflicts.resolvedByAgent", { run: res.resolver_run.id })
            : t("mergeConflicts.resolvedByAgentNoRun")}
      </span>
      <span data-testid={`${testId}-state`}>
        {run === null
          ? t("mergeConflicts.reviewWaits")
          : run.status === "running"
            ? t("mergeConflicts.reviewRunning", { run: run.id })
            : t("mergeConflicts.reviewQueued", { run: run.id })}
      </span>
      {run === null && res.error !== "" && <span dir="auto" data-testid={`${testId}-error`}>{res.error}</span>}
    </Stack>
  );
}
