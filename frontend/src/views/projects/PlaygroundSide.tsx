import { useEffect, useRef, useState, type ReactNode } from "react";
import { useSearchParams } from "react-router";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Paper from "@mui/material/Paper";

import type { Instance, InstanceChanges, PlaygroundAgents } from "../../api/types";
import { getInstanceChanges } from "../../api/workspace";
import { InlineAlert } from "../../design-system/components/feedback";
import { LoadingLine } from "../../design-system/components/states";
import { PanelTabs, tabPanelProps } from "../../design-system/components/tabs";
import ConvertPanel from "./ConvertPanel";
import InstanceStack from "./InstanceStack";
import { opLive, type When } from "./instanceState";
import PlaygroundChanges, { PlaygroundGitHub, type ChangesRead } from "./PlaygroundChanges";
import PlaygroundServices from "./PlaygroundServices";
import type { GoOnDraft } from "./RunStopped";
import { isLive, useNewestConvert } from "./useSetupRun";

const SIDE_TABS = ["stack", "changes", "github", "convert"] as const;
type SideTab = (typeof SIDE_TABS)[number];
const isSideTab = (v: string | null): v is SideTab => SIDE_TABS.includes(v as SideTab);

/** What a low window leaves of the sticky column's parts, px: a chat or two, and the tabs with the start of theirs. */
const CHATS_MIN_PX = 120;
const TABS_MIN_PX = 200;

type Props = {
  slug: string;
  instance: Instance;
  staff: boolean;
  when: When;
  /** Its worktree is made: its changes can be read, and it can be converted. */
  made: boolean;
  making: boolean;
  /** Bumped each time a chat turn ends: what the worktree holds may have changed (its commits). */
  turnsEnded: number;
  /** The linked subagents at work in it, for which Convert waits unless the person goes on. */
  holding: PlaygroundAgents["holding"];
  onChanged: () => void;
  /** Between its services and its tabs: the chats, where the page has a right column. */
  chats: ReactNode;
  /** Sticky beside the chat, scrolling on its own (the page's wide layout). */
  sticky: boolean;
  testId: string;
};

/**
 * **A playground page's side panel**: beside the chat, sticky while the chat scrolls, its **Services** (always in view:
 * each service's health, its page and its port, `PlaygroundServices`), its **Chats** (`PlaygroundChats`, handed in), then
 * its tabs, never pushed out of sight (the chats give way first): **Stack** (Start, Stop, Discard,
 * where it lives and `./stack status` folded), **Changes** (per repo, files by folder), **GitHub**
 * (each repo's branch against its base; nothing is pushed until Convert) and **Convert** (to an issue, JSW-123). The tab
 * is in the address (`?tab=`), so a link opens it; without one, Convert when a conversion runs as the page opens, else
 * Stack. Its newest conversion is held here, whichever tab is open (`useNewestConvert`), so Convert always opens on it,
 * whoever started it (backlog 783). Its changes (`repos.sh diff`) are read once for both tabs that show them, again
 * after each op of it and each chat turn, and on request; the last answer stays on screen while they are read again.
 */
export default function PlaygroundSide({ slug, instance, staff, when, made, making, turnsEnded, holding, onChanged, chats, sticky, testId }: Props) {
  const { t } = useTranslation();
  const [params, setParams] = useSearchParams();
  const asked = params.get("tab");
  const { latest: convertLatest, failed: convertUnread, reread: rereadConvert } = useNewestConvert(slug, instance.id);
  const [anyway, setAnyway] = useState(false);  // Convert beside a subagent at work: the person's word, for as long as it works
  if (anyway && holding.length === 0) setAnyway(false);
  const waits = holding.length > 0 && !anyway;
  const waitsWhy = holding.length === 0 ? "" : t("playgrounds.agents.wait.convert", { name: holding[0].description || holding[0].id });
  const [goOnDraft, setGoOnDraft] = useState<GoOnDraft | null>(null);  // kept here: the Convert tab may be left and come back to
  // Chosen once, by the first read: a conversion that starts or ends later never moves the reader to another tab.
  const [opening, setOpening] = useState<SideTab | null>(null);
  if (opening === null && convertLatest !== undefined) setOpening(isLive(convertLatest) ? "convert" : "stack");
  const tab: SideTab = isSideTab(asked) ? asked : opening ?? "stack";
  // A conversion that started or ended, whichever tab is open: the page reads its playground again (converted, it is the
  // issue's, and the page opens it).
  const convertAt = convertLatest === undefined ? null : `${convertLatest?.id ?? 0}:${isLive(convertLatest)}`;
  const convertWas = useRef(convertAt);
  useEffect(() => {
    if (convertWas.current !== null && convertAt !== convertWas.current) onChanged();
    convertWas.current = convertAt;
    // `onChanged` is a fresh closure each render; only the conversion's start and end matter.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [convertAt]);
  const pick = (next: string) => setParams((p) => { const q = new URLSearchParams(p); q.set("tab", next); return q; }, { replace: true });

  const [version, setVersion] = useState(0);
  const key = `${slug}:${instance.id}:${instance.last_op?.id ?? 0}:${instance.last_op?.status ?? ""}:${turnsEnded}:${version}`;
  const [changes, setChanges] = useState<{ key: string; data?: InstanceChanges; error?: unknown }>({ key: "" });
  useEffect(() => {
    if (!made) return;
    let live = true;
    getInstanceChanges(slug, instance.id).then(
      (data) => live && setChanges({ key, data }),
      (error: unknown) => live && setChanges((prev) => ({ key, data: prev.data, error })),
    );
    return () => { live = false; };
    // `key` names everything the read depends on.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, made]);
  const read: ChangesRead = { data: changes.data, error: changes.error, loading: changes.key !== key, reread: () => setVersion((v) => v + 1) };
  const fileCount = changes.data?.repos.reduce((n, r) => n + r.files.length + r.uncommitted.length, 0);

  const tabs = [
    { id: "stack", label: t("playgrounds.side.stack") },
    { id: "changes", label: fileCount === undefined ? t("playgrounds.side.changes") : t("playgrounds.side.changesCount", { count: fileCount }) },
    { id: "github", label: t("playgrounds.side.github") },
    { id: "convert", label: t("playgrounds.side.convert") },
  ];
  const notMade = <InlineAlert severity="info" testId={`${testId}-not-made`}>{t("playgrounds.page.notMade")}</InlineAlert>;
  const panel = (() => {
    switch (tab) {
      case "stack":
        return (
          <>
            {!made && !making && instance.last_op?.status === "failed" && (
              <Box sx={{ mb: 1.5 }}><InlineAlert severity="warning" testId="playground-make-failed">{t("playgrounds.makeFailed")}</InlineAlert></Box>
            )}
            <InstanceStack slug={slug} instance={instance} staff={staff} when={when} onChanged={onChanged} compact testId="playground-stack" />
          </>
        );
      case "changes":
        return made ? <PlaygroundChanges read={read} testId="playground-changes" /> : notMade;
      case "github":
        return made ? <PlaygroundGitHub read={read} testId="playground-github" /> : notMade;
      case "convert":
        if (!made) return <InlineAlert severity="info" testId={`${testId}-convert-not-made`}>{t("playgrounds.side.convertNotMade")}</InlineAlert>;
        if (convertUnread) {
          return (
            <InlineAlert severity="error" testId={`${testId}-convert-error`} action={<Button size="small" color="inherit" onClick={rereadConvert}>{t("playgrounds.convert.readAgain")}</Button>}>
              {t("playgrounds.convert.readError")}
            </InlineAlert>
          );
        }
        if (convertLatest === undefined) return <LoadingLine testId={`${testId}-convert-loading`}>{t("playgrounds.page.loading")}</LoadingLine>;
        return (
          <Box data-testid="playground-convert-section">
            {waits && !isLive(convertLatest) && (
              <Box sx={{ mb: 1.5 }}>
                <InlineAlert
                  severity="warning"
                  action={<Button size="small" color="inherit" disabled={!staff} onClick={() => setAnyway(true)} data-testid={`${testId}-convert-anyway`}>{t("playgrounds.agents.wait.convertAnyway")}</Button>}
                  testId={`${testId}-convert-waits`}
                >
                  <span dir="auto">{waitsWhy}</span>
                </InlineAlert>
              </Box>
            )}
            <ConvertPanel
              slug={slug}
              instanceId={instance.id}
              initial={convertLatest}
              staff={staff}
              blocked={opLive(instance.last_op) ? t("playgrounds.convert.opLive") : waits ? waitsWhy : ""}
              anyway={anyway}
              draft={goOnDraft}
              onDraft={setGoOnDraft}
              onChanged={rereadConvert}
              testId="playground-convert"
            />
          </Box>
        );
    }
  })();

  const tabsCard = (
    <Paper variant="outlined" data-testid={testId} sx={{ borderRadius: 2, flex: "0 1 auto", minWidth: 0, minHeight: sticky ? TABS_MIN_PX : 0, overflow: "hidden", display: "flex", flexDirection: "column" }}>
      <PanelTabs tabs={tabs} value={tab} onChange={pick} ariaLabel={t("playgrounds.side.tabs")} idPrefix={testId} testId={`${testId}-tabs`} />
      <Box {...tabPanelProps(testId, tab)} data-testid={`${testId}-panel-${tab}`} sx={{ p: 2, minHeight: 0, overflowY: "auto", overflowX: "hidden" }}>
        {panel}
      </Box>
    </Paper>
  );
  return (
    <Box
      sx={{
        display: "flex",
        flexDirection: "column",
        gap: 2,
        minWidth: 0,
        ...(sticky && {
          position: "sticky",
          top: 0,
          // The window less the shell's header and footer and the page's padding: the tabs scroll on their own.
          maxHeight: "calc(100dvh - 150px)",
          // A window too low for all of it: the column scrolls rather than hide its end.
          overflowY: "auto",
        }),
      }}
    >
      {/* Its services, always in view whatever tab is open (round 2 of idea 45). */}
      {made && <Box sx={{ flex: "none" }}><PlaygroundServices slug={slug} instance={instance} staff={staff} when={when} testId="playground-services" /></Box>}
      {chats !== null && <Box sx={{ flex: "0 1 auto", minHeight: CHATS_MIN_PX, display: "flex", flexDirection: "column" }}>{chats}</Box>}
      {tabsCard}
    </Box>
  );
}
