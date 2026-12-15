import { useEffect, useState } from "react";
import { Link as RouterLink, Navigate, useParams } from "react-router";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";

import { ApiError } from "../../api/client";
import { getConvertRuns, type SetupRun } from "../../api/setup";
import type { Instance } from "../../api/types";
import { getInstance } from "../../api/workspace";
import { InlineAlert, StateBadge } from "../../design-system/components/feedback";
import { LoadingLine } from "../../design-system/components/states";
import { issuePath } from "../../lib/workspace/issuePath";
import { useIsStaff } from "../auth/AuthProvider";
import { usePageTitle } from "../main/pageTitle";
import ScreenHeader from "../shared/ScreenHeader";
import { LIVE_POLL_MS } from "../shared/pollPeriods";
import { ofFamilies, useEventRefresh } from "../shared/useEventRefresh";
import ConvertPanel from "./ConvertPanel";
import InstanceStack from "./InstanceStack";
import { INSTANCE_FAMILIES, isKept, opLive, STATE_BADGE, type When } from "./instanceState";
import PlaygroundAge from "./PlaygroundAge";
import PlaygroundChanges from "./PlaygroundChanges";
import PlaygroundChat from "./PlaygroundChat";

/**
 * `/projects/:slug/playgrounds/:instanceId` — **a playground's page** (JSW-122): a worktree with no issue yet. Its stack
 * (state, URLs, Start, Stop and Discard, which asks first and names what goes), its changes per repo (`repos.sh diff`),
 * its chat (JSW-124): a Claude session in its worktree, a turn per message, beside the stack so its URLs stay in view,
 * and Convert to issue (JSW-123: the assigner's playground mode in its worktree; the chat takes no message while it
 * runs). Read again on its project's instance events; polled, while the stream is down, as long as an op of it runs. A
 * discarded one is kept, read only (its chat too). Once converted, its row is the issue's: the page opens the issue
 * view, whose Stack tab keeps the chat, read only.
 */
export default function PlaygroundMain() {
  const { t, i18n } = useTranslation();
  const { slug = "", instanceId = "" } = useParams();
  const id = Number(instanceId);
  const staff = useIsStaff();
  const [row, setRow] = useState<{ id: number; data: Instance } | null>(null);
  const [error, setError] = useState<unknown>(undefined);
  // Each chat turn that ends may have committed: the changes are read again (their key).
  const [turnsEnded, setTurnsEnded] = useState(0);
  const instance = row?.id === id ? row.data : null;
  // Its convert runs' latest (JSW-123), read once per playground: the panel follows it from there.
  const [converts, setConverts] = useState<{ id: number; latest: SetupRun | null } | null>(null);
  const convertLatest = converts?.id === id ? converts : null;
  usePageTitle(instance?.playground?.name);
  useEffect(() => {
    void getConvertRuns(slug, id).then((data) => setConverts({ id, latest: data.latest }), () => setConverts({ id, latest: null }));
  }, [slug, id]);

  const load = () =>
    getInstance(slug, id).then((data) => { setRow({ id, data }); setError(undefined); }, (cause: unknown) => setError(cause));
  useEffect(() => {
    void getInstance(slug, id).then((data) => { setRow({ id, data }); setError(undefined); }, (cause: unknown) => setError(cause));
  }, [slug, id]);
  useEventRefresh(ofFamilies(INSTANCE_FAMILIES, slug), () => void load(), { active: opLive(instance?.last_op ?? null), fallbackMs: LIVE_POLL_MS });

  if (instance === null) {
    if (error === undefined) return <LoadingLine testId="playground-loading">{t("playgrounds.page.loadingPage")}</LoadingLine>;
    const missing = error instanceof ApiError && error.status === 404;
    return <InlineAlert severity={missing ? "warning" : "error"} testId="playground-error">{missing ? t("playgrounds.page.notFound") : t("playgrounds.page.loadError")}</InlineAlert>;
  }
  // Converted (JSW-123): the row is its issue's now, and so is the page.
  if (instance.kind === "issue" && instance.issue_key !== "") return <Navigate to={issuePath(instance.issue_key, "issue")} replace />;
  if (instance.kind !== "playground") return <InlineAlert severity="warning" testId="playground-error">{t("playgrounds.page.notFound")}</InlineAlert>;

  const when: When = (v) => new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium", timeStyle: "short" }).format(new Date(v));
  const name = instance.playground?.name ?? instance.branch;
  const made = instance.playground?.made ?? true;
  const kept = isKept(instance);
  const making = instance.last_op?.action === "make" && opLive(instance.last_op);
  const subtitle = (
    <Stack direction="row" component="span" sx={{ gap: 1, alignItems: "center", flexWrap: "wrap" }}>
      <RouterLink to={`/projects/${encodeURIComponent(slug)}/instances`}>{slug}</RouterLink>
      <span>·</span>
      <Box component="span" dir="ltr" sx={{ fontFamily: "monospace" }}>{instance.branch}</Box>
      <span>·</span>
      <PlaygroundAge created={instance.created} testId="playground-age" />
    </Stack>
  );

  const side = (
    <>
      {kept ? (
        <InlineAlert severity="info" testId="playground-kept">
          {t(instance.state === "wiped" ? "playgrounds.page.discarded" : "playgrounds.page.gone", { when: instance.retired_at === null ? "" : when(instance.retired_at) })}
        </InlineAlert>
      ) : (
        <Box component="section" aria-labelledby="playground-stack-title">
          <Typography variant="h6" component="h2" id="playground-stack-title" sx={{ mb: 1 }}>{t("playgrounds.page.stack")}</Typography>
          {!made && !making && instance.last_op?.status === "failed" && (
            <InlineAlert severity="warning" testId="playground-make-failed">{t("playgrounds.makeFailed")}</InlineAlert>
          )}
          <InstanceStack slug={slug} instance={instance} staff={staff} when={when} onChanged={() => void load()} testId="playground-stack" />
        </Box>
      )}
      {!kept && made && convertLatest !== null && (
        <Box component="section" data-testid="playground-convert-section">
          <ConvertPanel
            slug={slug}
            instanceId={instance.id}
            initial={convertLatest.latest}
            staff={staff}
            blocked={opLive(instance.last_op) ? t("playgrounds.convert.opLive") : ""}
            onChanged={() => void load()}
            testId="playground-convert"
          />
        </Box>
      )}
      {!kept && (made ? (
        // Read again after each op of it ends, and each chat turn (its key): either may change what it holds.
        <PlaygroundChanges key={`${instance.last_op?.id ?? 0}:${instance.last_op?.status ?? ""}:${turnsEnded}`} slug={slug} instanceId={instance.id} testId="playground-changes" />
      ) : (
        <InlineAlert severity="info" testId="playground-not-made">{t("playgrounds.page.notMade")}</InlineAlert>
      ))}
    </>
  );
  // The chat once there is a worktree to talk in, or what a kept one said.
  const chatShown = made || kept;

  return (
    <Box sx={{ display: "flex", flexDirection: "column", gap: 3 }} data-testid="playground">
      <ScreenHeader
        title={name}
        subtitle={subtitle}
        actions={<StateBadge state={making ? "running" : STATE_BADGE[instance.state]} label={making ? t("playgrounds.making") : t(`instances.state.${instance.state}`)} testId="playground-state" />}
      />
      {chatShown ? (
        <Box sx={{ display: "grid", gap: 3, alignItems: "start", gridTemplateColumns: { xs: "minmax(0, 1fr)", lg: "minmax(0, 3fr) minmax(0, 2fr)" } }}>
          <PlaygroundChat slug={slug} instanceId={instance.id} staff={staff} readOnly={kept} onTurnEnded={() => setTurnsEnded((n) => n + 1)} testId="playground-chat" />
          <Box sx={{ display: "flex", flexDirection: "column", gap: 3, minWidth: 0 }}>{side}</Box>
        </Box>
      ) : side}
    </Box>
  );
}
