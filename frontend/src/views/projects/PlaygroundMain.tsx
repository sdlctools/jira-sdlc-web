import { useEffect, useState } from "react";
import { Link as RouterLink, Navigate, useParams, useSearchParams } from "react-router";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Stack from "@mui/material/Stack";
import useMediaQuery from "@mui/material/useMediaQuery";
import type { Theme } from "@mui/material/styles";

import { ApiError } from "../../api/client";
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
import { INSTANCE_FAMILIES, isKept, opLive, STATE_BADGE, type When } from "./instanceState";
import PlaygroundAge from "./PlaygroundAge";
import PlaygroundChats from "./PlaygroundChats";
import PlaygroundSide from "./PlaygroundSide";
import PlaygroundTalk, { chatsView } from "./PlaygroundTalk";
import { useOpenChat } from "./useOpenChat";
import { usePlaygroundAgents } from "./usePlaygroundAgents";

/**
 * `/projects/:slug/playgrounds/:instanceId` — **a playground's page** (JSW-122): a worktree with no issue yet. Its chat
 * (JSW-124): a Claude session in its worktree, a turn per message; under a tab of the same column, its subagents and
 * the leads' that worked in it, and every run (`PlaygroundTalk`); beside them, sticky while the chat scrolls, its
 * services, its chats (`PlaygroundChats`) and its panel's tabs (`PlaygroundSide`): its stack (URLs, Start, Stop and Discard, which asks first and names what goes), its changes
 * per repo (`repos.sh diff`), what GitHub will get, and Convert to issue (JSW-123: the assigner's playground mode in its
 * worktree; the chat takes no message while it runs). Read again on its project's instance events; polled, while the stream is down, as long as an op of it runs. A
 * discarded one is kept, read only (its chat too). Once converted, its row is the issue's: the page opens the issue
 * view, whose Stack tab keeps the chat, read only.
 */
export default function PlaygroundMain() {
  const { slug = "", instanceId = "" } = useParams();
  return <Playground key={`${slug}/${instanceId}`} slug={slug} id={Number(instanceId)} />;
}

function Playground({ slug, id }: { slug: string; id: number }) {
  const { t, i18n } = useTranslation();
  const [, setParams] = useSearchParams();
  const staff = useIsStaff();
  // Side by side (the chat and its panel), the panel sticks beside the chat and scrolls on its own.
  const wide = useMediaQuery((theme: Theme) => theme.breakpoints.up("lg"));
  const [row, setRow] = useState<{ id: number; data: Instance } | null>(null);
  const [error, setError] = useState<unknown>(undefined);
  // Each chat turn that ends may have committed: the changes are read again (their key).
  const [turnsEnded, setTurnsEnded] = useState(0);
  const instance = row?.id === id ? row.data : null;
  const agents = usePlaygroundAgents(slug, id);
  // The chat once there is a worktree to talk in, or what a kept one said; its panel beside it.
  const made = instance?.playground?.made ?? true;
  const kept = instance !== null && isKept(instance);
  const twoColumns = made || kept;
  const chat = useOpenChat(id, instance !== null && instance.kind === "playground" && twoColumns);
  usePageTitle(instance?.playground?.name);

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

  // In the right column; where there is none (a narrow window), the chat's own header has them.
  const listed = twoColumns && wide;
  const chats = listed
    ? <PlaygroundChats read={chat} onOpen={(one) => { void chat.show(one); setParams(chatsView, { replace: true }); }} staff={staff} closed={kept} testId="playground-chats" />
    : null;

  return (
    <Box sx={{ display: "flex", flexDirection: "column", gap: 3, minWidth: 0 }} data-testid="playground">
      <ScreenHeader
        title={name}
        subtitle={subtitle}
        actions={<StateBadge state={making ? "running" : STATE_BADGE[instance.state]} label={making ? t("playgrounds.making") : t(`instances.state.${instance.state}`)} testId="playground-state" />}
      />
      <Box sx={{ display: "grid", gap: 3, alignItems: "start", gridTemplateColumns: { xs: "minmax(0, 1fr)", lg: twoColumns ? "minmax(0, 3fr) minmax(0, 2fr)" : "minmax(0, 1fr)" } }}>
        {twoColumns && <PlaygroundTalk key={`talk-${instance.id}`} slug={slug} instanceId={instance.id} staff={staff} readOnly={kept} agents={agents} chat={chat} listed={listed} onTurnEnded={() => setTurnsEnded((n) => n + 1)} testId="playground-chat" />}
        {kept ? (
          <Stack sx={{ gap: 2, minWidth: 0, ...(wide && { position: "sticky", top: 0 }) }}>
            <InlineAlert severity="info" testId="playground-kept">
              {t(instance.state === "wiped" ? "playgrounds.page.discarded" : "playgrounds.page.gone", { when: instance.retired_at === null ? "" : when(instance.retired_at) })}
            </InlineAlert>
            {chats}
          </Stack>
        ) : (
          <PlaygroundSide
            key={instance.id}
            slug={slug}
            instance={instance}
            staff={staff}
            when={when}
            made={made}
            making={making}
            turnsEnded={turnsEnded}
            holding={agents.data?.holding ?? []}
            onChanged={() => void load()}
            chats={chats}
            sticky={made && wide}
            testId="playground-side"
          />
        )}
      </Box>
    </Box>
  );
}
