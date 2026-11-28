import { useState } from "react";
import { useTranslation } from "react-i18next";
import type { TFunction } from "i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import SyncRoundedIcon from "@mui/icons-material/SyncRounded";

import { refusalText } from "../../api/client";
import type { MergeConflicts } from "../../api/types";
import { refreshConflicts } from "../../api/workspace";
import { InlineAlert, StateBadge } from "../../design-system/components/feedback";

const repoName = (repo: string, root: string) => (repo === "." ? root : repo);

/** "Conflicts with <KEY> in <repo>"; the root has its own sentence (a language may not glue a preposition to it). */
const pairLabel = (t: TFunction, pair: MergeConflicts["pairs"][number]) =>
  pair.repo === "."
    ? t("mergeConflicts.pairRoot", { key: pair.key || pair.branch })
    : t("mergeConflicts.pair", { key: pair.key || pair.branch, repo: pair.repo });

/**
 * **A row's merge-conflict badges** (JSW-32): "Paused: merge conflict" when the plugin's gate last read `conflict`, and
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
  /** Staff on the app that may act on this worktree: Refresh is offered enabled. */
  acts: boolean;
  when: (v: string) => string;
  onChanged: () => void;
  testId: string;
};

/**
 * **The merge-conflict card** (JSW-32, part A: read-only). A paused issue says so, with the gate's reason, the repos and
 * files that conflict with their base, and the way out by hand: merge the base in the worktree, resolve, push, then
 * Refresh, which reads `repos.sh conflicts` and the gate again (not the Behind Refresh, which runs the executor). Another
 * issue's branch this one conflicts with is a warning, not a pause. A check that couldn't be read says so.
 */
export function MergeConflictCard({ slug, instanceId, merge, acts, when, onChanged, testId }: CardProps) {
  const { t } = useTranslation();
  const [busy, setBusy] = useState(false);
  const [refused, setRefused] = useState<string | null>(null);
  const unread = merge.error !== "" || merge.errors.length > 0;
  if (!merge.paused && merge.pairs.length === 0 && !unread) return null;
  const root = t("mergeConflicts.root");

  const refresh = async () => {
    setBusy(true);
    setRefused(null);
    try {
      await refreshConflicts(slug, instanceId);
      onChanged();
    } catch (cause) {
      setRefused(refusalText(cause));
    } finally {
      setBusy(false);
    }
  };

  const refreshButton = (
    <Button size="small" startIcon={<SyncRoundedIcon />} disabled={!acts || busy} onClick={() => void refresh()} data-testid={`${testId}-refresh`}>
      {t("mergeConflicts.refresh")}
    </Button>
  );

  return (
    <Stack sx={{ gap: 1 }} data-testid={testId}>
      {merge.paused && (
        <InlineAlert severity="error" title={t("mergeConflicts.paused")} testId={`${testId}-paused`}>
          <Stack component="span" sx={{ gap: 0.5 }}>
            {merge.reason !== "" && <span dir="ltr" data-testid={`${testId}-reason`}>{merge.reason}</span>}
            {merge.base.map((row) => (
              <span key={`${row.repo}:${row.against}`} data-testid={`${testId}-base-${row.repo}`}>
                {row.repo === "." ? t("mergeConflicts.inRoot", { against: row.against }) : t("mergeConflicts.inRepo", { repo: row.repo, against: row.against })}{" "}
                <span dir="ltr">{row.files.join(", ")}</span>
              </span>
            ))}
            <span>{t("mergeConflicts.pausedIntro")}</span>
            <span>
              {t("mergeConflicts.worktree")}{" "}
              <Box component="span" dir="ltr" sx={{ fontFamily: "monospace" }} data-testid={`${testId}-worktree`}>{merge.worktree}</Box>
            </span>
            <span>{refreshButton}</span>
          </Stack>
        </InlineAlert>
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
