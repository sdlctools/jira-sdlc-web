import { useState } from "react";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import RefreshRoundedIcon from "@mui/icons-material/RefreshRounded";

import type { InstanceChanges, RepoChanges } from "../../api/types";
import { getInstanceChanges } from "../../api/workspace";
import { InlineAlert } from "../../design-system/components/feedback";
import { LoadingLine } from "../../design-system/components/states";
import { useLoad } from "../shared/useLoad";

const mono = { fontFamily: "monospace" } as const;

/** A repo's name as shown: the root's ("."), or a member's path. */
function RepoName({ repo }: { repo: string }) {
  const { t } = useTranslation();
  return repo === "." ? <>{t("playgrounds.root")}</> : <span dir="ltr">{repo}</span>;
}

/**
 * **A playground's changes per repo** (JSW-122): `repos.sh diff` read now (`changes/`), one block per repo, the root
 * first: its commits ahead of its base, the files changed and what is uncommitted. A repo that couldn't be read says
 * so: unknown, never "no changes". Read again on request.
 */
export default function PlaygroundChanges({ slug, instanceId, testId }: { slug: string; instanceId: number; testId: string }) {
  const { t } = useTranslation();
  const [version, setVersion] = useState(0);
  const loaded = useLoad(() => getInstanceChanges(slug, instanceId), `changes:${slug}:${instanceId}:${version}`);
  const data = loaded.data;
  return (
    <Box component="section" aria-labelledby={`${testId}-title`} data-testid={testId}>
      <Stack direction="row" sx={{ alignItems: "center", gap: 2, flexWrap: "wrap", mb: 1 }}>
        <Typography variant="h6" component="h2" id={`${testId}-title`}>{t("playgrounds.page.changes")}</Typography>
        <Box sx={{ flexGrow: 1 }} />
        <Button variant="outlined" startIcon={<RefreshRoundedIcon />} onClick={() => setVersion((v) => v + 1)} disabled={loaded.loading} data-testid={`${testId}-reread`}>
          {t("playgrounds.page.reread")}
        </Button>
      </Stack>
      <Typography variant="body2" sx={{ color: "text.secondary", mb: 1 }}>{t("playgrounds.page.changesIntro")}</Typography>
      {loaded.error !== undefined && <InlineAlert severity="error" testId={`${testId}-error`}>{t("playgrounds.page.error")}</InlineAlert>}
      {data === undefined && loaded.error === undefined && <LoadingLine testId={`${testId}-loading`}>{t("playgrounds.page.loading")}</LoadingLine>}
      {data !== undefined && data.error !== "" && data.repos.length === 0 && (
        <InlineAlert severity="info" testId={`${testId}-unread`}><span dir="auto">{data.error}</span></InlineAlert>
      )}
      {data !== undefined && (
        <Stack sx={{ gap: 2 }}>
          {data.repos.map((repo) => <RepoBlock key={repo.repo} repo={repo} testId={`${testId}-repo-${repo.repo === "." ? "root" : repo.repo}`} />)}
        </Stack>
      )}
    </Box>
  );
}

function RepoBlock({ repo, testId }: { repo: RepoChanges; testId: string }) {
  const { t } = useTranslation();
  return (
    <Box data-testid={testId}>
      <Typography variant="subtitle1" component="h3">
        <RepoName repo={repo.repo} /> <Box component="span" dir="ltr" sx={{ ...mono, color: "text.secondary" }}>{repo.branch}</Box>
      </Typography>
      {repo.error !== "" ? (
        <InlineAlert severity="warning" testId={`${testId}-error`}>
          <span dir="auto">{t("playgrounds.page.unreadable", { error: repo.error })}</span>
        </InlineAlert>
      ) : (
        <>
          <Typography variant="body2" sx={{ color: "text.secondary" }} data-testid={`${testId}-counts`}>
            {repo.changed ? t("playgrounds.page.counts", { ahead: repo.ahead ?? "?", behind: repo.behind ?? "?", base: repo.base }) : t("playgrounds.page.nothing")}
          </Typography>
          <PathList title={t("playgrounds.page.commits")} items={repo.commits.map((c) => `${c.sha.slice(0, 10)} ${c.subject}`)} testId={`${testId}-commits`} />
          <PathList title={t("playgrounds.page.files")} items={repo.files.map((f) => `${f.status}\t${f.path}`)} testId={`${testId}-files`} />
          <PathList title={t("playgrounds.page.uncommitted")} items={repo.uncommitted.map((f) => `${f.status}\t${f.path}`)} testId={`${testId}-uncommitted`} />
        </>
      )}
    </Box>
  );
}

function PathList({ title, items, testId }: { title: string; items: string[]; testId: string }) {
  if (items.length === 0) return null;
  return (
    <Box sx={{ mt: 1 }} data-testid={testId}>
      <Typography variant="subtitle2" component="h4">{title}</Typography>
      <Box component="ul" sx={{ my: 0.5, paddingInlineStart: 3 }}>
        {items.map((item) => (
          <li key={item}><Box component="span" dir="ltr" sx={{ ...mono, whiteSpace: "pre" }}>{item}</Box></li>
        ))}
      </Box>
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
