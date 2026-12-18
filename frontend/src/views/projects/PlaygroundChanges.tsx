import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import RefreshRoundedIcon from "@mui/icons-material/RefreshRounded";

import type { ChangedPath, InstanceChanges, RepoChanges } from "../../api/types";
import { InlineAlert } from "../../design-system/components/feedback";
import { DisclosureRow, KeyValueList } from "../../design-system/components/lists";
import { LoadingLine } from "../../design-system/components/states";
import { LabelChip, type LabelChipTone } from "../../design-system/components/tables";
import { groupByFolder, kindOf } from "./playgroundFormat";

const mono = { fontFamily: "monospace" } as const;

/** A repo's name as shown: the root's ("."), or a member's path. */
function RepoName({ repo }: { repo: string }) {
  const { t } = useTranslation();
  return repo === "." ? <>{t("playgrounds.root")}</> : <span dir="ltr">{repo}</span>;
}

/** What the Changes and GitHub tabs read: `repos.sh diff` now (`changes/`), the last answer kept while it is read again. */
export type ChangesRead = { data: InstanceChanges | undefined; error: unknown; loading: boolean; reread: () => void };

/** The read's states, shared by both tabs: failed, first read, nothing readable; else null and the repos. */
function ReadState({ read, testId }: { read: ChangesRead; testId: string }) {
  const { t } = useTranslation();
  const { data } = read;
  return (
    <>
      {read.error !== undefined && <InlineAlert severity="error" testId={`${testId}-error`}>{t("playgrounds.page.error")}</InlineAlert>}
      {data === undefined && read.error === undefined && <LoadingLine testId={`${testId}-loading`}>{t("playgrounds.page.loading")}</LoadingLine>}
      {data !== undefined && data.error !== "" && data.repos.length === 0 && (
        <InlineAlert severity="info" testId={`${testId}-unread`}><span dir="auto">{data.error}</span></InlineAlert>
      )}
    </>
  );
}

/** A tab's first line: what it shows, and "Read them again". */
function ReadBar({ intro, read, testId }: { intro: string; read: ChangesRead; testId: string }) {
  const { t } = useTranslation();
  return (
    <Stack direction="row" sx={{ alignItems: "flex-start", gap: 1, mb: 1.5 }}>
      <Typography variant="body2" sx={{ color: "text.secondary", flex: 1 }}>{intro}</Typography>
      <Button size="small" startIcon={<RefreshRoundedIcon />} onClick={read.reread} disabled={read.loading} data-testid={`${testId}-reread`} sx={{ flex: "none" }}>
        {t("playgrounds.page.reread")}
      </Button>
    </Stack>
  );
}

/** A repo's heading in a tab: its name and its branch. */
function RepoHeading({ repo, id }: { repo: RepoChanges; id: string }) {
  return (
    <Typography variant="subtitle2" component="h3" id={id} sx={{ display: "flex", flexWrap: "wrap", alignItems: "baseline", columnGap: 1, minWidth: 0 }}>
      <RepoName repo={repo.repo} />
      <Box component="span" dir="ltr" sx={{ ...mono, typography: "caption", color: "text.secondary", overflowWrap: "anywhere" }}>{repo.branch}</Box>
    </Typography>
  );
}

/**
 * **A playground's Changes tab** (JSW-122): per repo, the root first, its position against its base, its commits (folded),
 * its files grouped by top-level folder (each group folded, with its count and its kinds of change) and what is
 * uncommitted. A repo that couldn't be read says so: unknown, never "no changes".
 */
export default function PlaygroundChanges({ read, testId }: { read: ChangesRead; testId: string }) {
  const { t } = useTranslation();
  return (
    <Box data-testid={testId}>
      <ReadBar intro={t("playgrounds.page.changesIntro")} read={read} testId={testId} />
      <ReadState read={read} testId={testId} />
      {read.data !== undefined && (
        <Stack sx={{ gap: 2 }} divider={<Box sx={{ borderTop: 1, borderColor: "divider" }} />}>
          {read.data.repos.map((repo) => <RepoBlock key={repo.repo} repo={repo} testId={`${testId}-repo-${repoKey(repo.repo)}`} />)}
        </Stack>
      )}
    </Box>
  );
}

const repoKey = (repo: string) => (repo === "." ? "root" : repo);

function RepoBlock({ repo, testId }: { repo: RepoChanges; testId: string }) {
  const { t } = useTranslation();
  const groups = useMemo(() => groupByFolder(repo.files), [repo.files]);
  return (
    <Box component="section" aria-labelledby={`${testId}-title`} data-testid={testId} sx={{ minWidth: 0 }}>
      <RepoHeading repo={repo} id={`${testId}-title`} />
      {repo.error !== "" ? (
        <InlineAlert severity="warning" testId={`${testId}-error`}>
          <span dir="auto">{t("playgrounds.page.unreadable", { error: repo.error })}</span>
        </InlineAlert>
      ) : (
        <>
          <Typography variant="caption" component="p" sx={{ color: "text.secondary", m: 0, mb: 0.5 }} data-testid={`${testId}-counts`}>
            {repo.changed ? t("playgrounds.page.counts", { ahead: repo.ahead ?? "?", behind: repo.behind ?? "?", base: repo.base }) : t("playgrounds.page.nothing")}
          </Typography>
          {repo.commits.length > 0 && (
            <DisclosureRow title={t("playgrounds.page.commitsCount", { count: repo.commits.length })} testId={`${testId}-commits`}>
              <CommitList commits={repo.commits} />
            </DisclosureRow>
          )}
          {repo.files.length > 0 && (
            <Box data-testid={`${testId}-files`} sx={{ mt: 0.5 }}>
              <Stack direction="row" sx={{ alignItems: "center", gap: 1, flexWrap: "wrap", px: 0.5, py: 0.5 }}>
                <Typography variant="body2" component="h4" sx={{ fontWeight: 600, m: 0 }}>{t("playgrounds.page.filesCount", { count: repo.files.length })}</Typography>
                <KindCounts files={repo.files} testId={`${testId}-files-kinds`} />
              </Stack>
              {groups.map((group, i) => (
                <DisclosureRow
                  key={group.folder}
                  title={(
                    <>
                      {group.folder === "" ? t("playgrounds.page.topLevel") : <span dir="ltr">{`${group.folder}/`}</span>}
                      <Typography component="span" variant="caption" sx={{ color: "text.secondary", marginInlineStart: 1 }}>{t("playgrounds.page.files", { count: group.files.length })}</Typography>
                    </>
                  )}
                  meta={<KindCounts files={group.files} testId={`${testId}-files-group-${i}-kinds`} />}
                  defaultExpanded={groups.length === 1}
                  testId={`${testId}-files-group-${i}`}
                >
                  <FileList files={group.files} strip={group.folder} />
                </DisclosureRow>
              ))}
            </Box>
          )}
          {repo.uncommitted.length > 0 && (
            <DisclosureRow
              title={t("playgrounds.page.uncommittedCount", { count: repo.uncommitted.length })}
              meta={<KindCounts files={repo.uncommitted} testId={`${testId}-uncommitted-kinds`} />}
              // Uncommitted work is what a Discard loses unnamed by any commit: shown when it is short.
              defaultExpanded={repo.uncommitted.length <= 5}
              testId={`${testId}-uncommitted`}
            >
              <FileList files={repo.uncommitted} strip="" />
            </DisclosureRow>
          )}
        </>
      )}
    </Box>
  );
}

const KIND_TONE: Record<string, LabelChipTone> = { A: "success", M: "info", D: "error", R: "secondary", C: "secondary", T: "warning", U: "warning", "?": "warning" };
const KINDS = ["A", "M", "D", "R", "C", "T", "U", "?"];

/** A kind of change as a small chip: its letter, read as its name. */
function KindChip({ kind, testId }: { kind: string; testId?: string }) {
  const { t } = useTranslation();
  return <LabelChip label={kind} tone={KIND_TONE[kind] ?? "primary"} name={KINDS.includes(kind) ? t(`playgrounds.page.status.${kind}`) : t("playgrounds.page.statusOther")} testId={testId} />;
}

/** How many files of each kind: `[A] 7 [M] 80 [D] 23`. */
function KindCounts({ files, testId }: { files: ChangedPath[]; testId: string }) {
  const counts = new Map<string, number>();
  for (const f of files) counts.set(kindOf(f.status), (counts.get(kindOf(f.status)) ?? 0) + 1);
  const order = [...counts.keys()].sort((a, b) => (KINDS.indexOf(a) + 1 || 99) - (KINDS.indexOf(b) + 1 || 99));
  return (
    <Box component="span" sx={{ display: "inline-flex", alignItems: "center", gap: 0.75 }} data-testid={testId}>
      {order.map((kind) => (
        <Box component="span" key={kind} sx={{ display: "inline-flex", alignItems: "center", gap: 0.25 }}>
          <KindChip kind={kind} />
          <Typography variant="caption" component="span" sx={{ color: "text.secondary" }}>{counts.get(kind)}</Typography>
        </Box>
      ))}
    </Box>
  );
}

/** Files, one a line: its kind, then its path (under `strip`, the folder its group names), wrapping anywhere. */
function FileList({ files, strip }: { files: ChangedPath[]; strip: string }) {
  return (
    <Box component="ul" sx={{ listStyle: "none", m: 0, p: 0 }}>
      {files.map((f) => (
        <Box component="li" key={`${f.status}:${f.path}`} sx={{ display: "flex", alignItems: "baseline", gap: 1, py: 0.25, minWidth: 0 }}>
          <KindChip kind={kindOf(f.status)} />
          <Box component="span" dir="ltr" sx={{ ...mono, typography: "caption", overflowWrap: "anywhere", minWidth: 0 }}>
            {strip === "" ? f.path : f.path.slice(strip.length + 1)}
          </Box>
        </Box>
      ))}
    </Box>
  );
}

/** Commits, one a line: the short sha, muted, then the subject, wrapping. */
function CommitList({ commits }: { commits: RepoChanges["commits"] }) {
  return (
    <Box component="ul" sx={{ listStyle: "none", m: 0, p: 0 }}>
      {commits.map((c) => (
        <Box component="li" key={c.sha} sx={{ display: "flex", alignItems: "baseline", gap: 1, py: 0.25, minWidth: 0 }}>
          <Box component="span" dir="ltr" sx={{ ...mono, typography: "caption", color: "text.secondary", flex: "none" }}>{c.sha.slice(0, 10)}</Box>
          <Typography variant="body2" component="span" dir="auto" sx={{ overflowWrap: "anywhere", minWidth: 0 }}>{c.subject}</Typography>
        </Box>
      ))}
    </Box>
  );
}

/** How many commits the GitHub tab lists before "Show the other N". */
const COMMITS_SHOWN = 8;

/**
 * **A playground's GitHub tab**: per repo, its branch and its base, how far ahead it is (the commits it holds that its
 * base doesn't, listed) and what landed on the base since it was cut (behind: a count, all `repos.sh diff` gives). Its
 * local git, read now: a playground is never pushed. After Convert to issue the page is the issue's, so nothing here
 * speaks of pull requests.
 */
export function PlaygroundGitHub({ read, testId }: { read: ChangesRead; testId: string }) {
  const { t } = useTranslation();
  return (
    <Box data-testid={testId}>
      <ReadBar intro={t("playgrounds.github.notPushed")} read={read} testId={testId} />
      <ReadState read={read} testId={testId} />
      {read.data !== undefined && (
        <Stack sx={{ gap: 2 }} divider={<Box sx={{ borderTop: 1, borderColor: "divider" }} />}>
          {read.data.repos.map((repo) => <GitHubRepo key={repo.repo} repo={repo} testId={`${testId}-repo-${repoKey(repo.repo)}`} />)}
        </Stack>
      )}
    </Box>
  );
}

function GitHubRepo({ repo, testId }: { repo: RepoChanges; testId: string }) {
  const { t } = useTranslation();
  const [all, setAll] = useState(false);
  const shown = all ? repo.commits : repo.commits.slice(0, COMMITS_SHOWN);
  return (
    <Box component="section" aria-labelledby={`${testId}-title`} data-testid={testId} sx={{ minWidth: 0 }}>
      <Typography variant="subtitle2" component="h3" id={`${testId}-title`} sx={{ mb: 0.5 }}><RepoName repo={repo.repo} /></Typography>
      {repo.error !== "" ? (
        <InlineAlert severity="warning" testId={`${testId}-error`}>
          <span dir="auto">{t("playgrounds.page.unreadable", { error: repo.error })}</span>
        </InlineAlert>
      ) : (
        <>
          <KeyValueList
            rows={[
              { id: "branch", label: t("playgrounds.github.branch"), value: repo.branch, dir: "ltr" },
              { id: "base", label: t("playgrounds.github.base"), value: repo.base, dir: "ltr" },
              { id: "ahead", label: t("playgrounds.github.position"), value: repo.ahead === null ? t("playgrounds.github.landedUnknown") : t("playgrounds.github.aheadCount", { count: repo.ahead }) },
              // What landed on the base since the playground was cut: a count (repos.sh diff names no subjects).
              {
                id: "behind",
                label: t("playgrounds.github.landed"),
                value: repo.behind === null ? t("playgrounds.github.landedUnknown") : repo.behind === 0 ? t("playgrounds.github.landedNone") : (
                  <Box component="span" sx={{ color: "warning.main", fontWeight: 600 }}>{t("playgrounds.github.landedCount", { count: repo.behind })}</Box>
                ),
              },
            ]}
            testId={`${testId}-facts`}
          />
          <Typography variant="body2" component="h4" sx={{ fontWeight: 600, mt: 1.5, mb: 0.5 }}>
            {repo.commits.length === 0 ? t("playgrounds.github.noCommits", { base: repo.base }) : t("playgrounds.github.commits", { base: repo.base, count: repo.commits.length })}
          </Typography>
          {repo.commits.length > 0 && <Box data-testid={`${testId}-commits`}><CommitList commits={shown} /></Box>}
          {!all && repo.commits.length > COMMITS_SHOWN && (
            <Button size="small" onClick={() => setAll(true)} data-testid={`${testId}-all-commits`} sx={{ marginInlineStart: -0.75 }}>
              {t("playgrounds.github.showAll", { count: repo.commits.length - COMMITS_SHOWN })}
            </Button>
          )}
        </>
      )}
    </Box>
  );
}

/**
 * **What a Discard loses** (JSW-122), in its confirm: per repo, its commits and its uncommitted paths, read when the
 * confirm opens; then what the server says goes with it (`lost`). Read failed: said, and the Discard still asks.
 */
export function DiscardSummary({ data, error, testId }: { data: InstanceChanges | undefined; error: boolean; testId: string }) {
  const { t } = useTranslation();
  if (error) return <InlineAlert severity="warning" testId={`${testId}-error`}>{t("playgrounds.discardError", { error: "—" })}</InlineAlert>;
  if (data === undefined) return <LoadingLine testId={`${testId}-loading`}>{t("playgrounds.discardLoading")}</LoadingLine>;
  const changed = data.repos.filter((r) => r.error !== "" || r.commits.length > 0 || r.uncommitted.length > 0);
  return (
    <Stack sx={{ gap: 1 }} data-testid={testId}>
      {data.error !== "" && (
        <InlineAlert severity="warning" testId={`${testId}-error`}>
          <span dir="auto">{t("playgrounds.discardError", { error: data.error })}</span>
        </InlineAlert>
      )}
      {changed.length === 0 && data.error === "" ? (
        <Typography variant="body2" data-testid={`${testId}-nothing`}>{t("playgrounds.discardNothing")}</Typography>
      ) : (
        <Box component="ul" sx={{ my: 0, paddingInlineStart: 3 }}>
          {changed.map((repo) => (
            <li key={repo.repo} data-testid={`${testId}-repo-${repo.repo === "." ? "root" : repo.repo}`}>
              <RepoName repo={repo.repo} /> <span dir="ltr">({repo.branch})</span>
              {": "}
              {[
                ...(repo.commits.length > 0 ? [t("playgrounds.discardCommits", { count: repo.commits.length })] : []),
                ...(repo.uncommitted.length > 0 ? [t("playgrounds.discardUncommitted", { count: repo.uncommitted.length })] : []),
                ...(repo.error !== "" ? [repo.error] : []),
              ].join(", ")}
              {repo.commits.length > 0 && (
                <Box component="ul" sx={{ my: 0.5, paddingInlineStart: 3 }}>
                  {repo.commits.map((c) => (
                    <li key={c.sha}><Box component="span" dir="ltr" sx={mono}>{`${c.sha.slice(0, 10)} ${c.subject}`}</Box></li>
                  ))}
                </Box>
              )}
            </li>
          ))}
        </Box>
      )}
      {data.lost !== "" && <Typography variant="body2" sx={{ color: "text.secondary" }} data-testid={`${testId}-lost`}><span dir="auto">{data.lost}</span></Typography>}
    </Stack>
  );
}
