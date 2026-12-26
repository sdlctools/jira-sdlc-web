import { useContext, useEffect, useState, type MouseEvent, type ReactNode } from "react";
import { useParams } from "react-router";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Link from "@mui/material/Link";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import OpenInNewRoundedIcon from "@mui/icons-material/OpenInNewRounded";
import { Link as RouterLink } from "react-router";

import { ApiError } from "../../api/client";
import type { Instance } from "../../api/types";
import { getInstance } from "../../api/workspace";
import { InlineAlert, StateBadge } from "../../design-system/components/feedback";
import { LoadingLine } from "../../design-system/components/states";
import { IconAction } from "../../design-system/components/toolbars";
import { issuePath } from "../../lib/workspace/issuePath";
import { AuthContext, useIsStaff } from "../auth/AuthProvider";
import DatabaseDownBanner from "../main/DatabaseDownBanner";
import InstanceBanner from "../main/InstanceBanner";
import { LIVE_POLL_MS } from "../shared/pollPeriods";
import { ofFamilies, useEventRefresh } from "../shared/useEventRefresh";
import { INSTANCE_FAMILIES, isKept, opLive, STATE_BADGE } from "./instanceState";
import PlaygroundChat from "./PlaygroundChat";
import { usePageTools } from "./usePageTools";

/** A link leaves the panel: it opens in a tab, whatever drew it (a reply's, a hint's), so the chat stays. */
const openInTab = (event: MouseEvent) => {
  const link = (event.target as Element).closest?.("a[href]");
  if (!(link instanceof HTMLAnchorElement)) return;
  event.preventDefault();
  window.open(link.href, "_blank", "noopener");
};

/**
 * `/projects/:slug/playgrounds/:instanceId/chat` — **a playground's chat alone**, with no shell: what the Chrome
 * extension's side panel frames beside the playground's running app (`frontend/extension/README.md`). It is the page's
 * own `PlaygroundChat`; in the panel the page's address, an element picked in it and pictures of it go with a message
 * (`usePageTools`); opened in a tab of its own it is the chat and nothing more. Every state it can be in says what to
 * do: signed out, not found, discarded, converted to an issue. A sign-in made in a tab is seen on coming back.
 */
export default function PlaygroundPanelMain() {
  const { t } = useTranslation();
  const { slug = "", instanceId = "" } = useParams();
  const id = Number(instanceId);
  const staff = useIsStaff();
  const auth = useContext(AuthContext);
  const refresh = auth?.refresh;
  const signedOut = auth?.session != null && !auth.session.authenticated;
  const tools = usePageTools();
  const [row, setRow] = useState<{ id: number; data: Instance } | null>(null);
  const [error, setError] = useState<unknown>(undefined);
  const instance = row?.id === id ? row.data : null;
  const load = () =>
    getInstance(slug, id).then((data) => { setRow({ id, data }); setError(undefined); }, (cause: unknown) => setError(cause));
  useEffect(() => {
    void getInstance(slug, id).then((data) => { setRow({ id, data }); setError(undefined); }, (cause: unknown) => setError(cause));
  }, [slug, id]);
  useEventRefresh(ofFamilies(INSTANCE_FAMILIES, slug), () => void load(), { active: opLive(instance?.last_op ?? null), fallbackMs: LIVE_POLL_MS });
  useEffect(() => {
    if (!signedOut || refresh === undefined) return;
    const again = () => { if (document.visibilityState === "visible") void refresh(); };
    document.addEventListener("visibilitychange", again);
    window.addEventListener("focus", again);
    return () => { document.removeEventListener("visibilitychange", again); window.removeEventListener("focus", again); };
  }, [signedOut, refresh]);

  const page = `/projects/${encodeURIComponent(slug)}/playgrounds/${id}`;
  const name = instance?.playground?.name ?? instance?.branch;
  const heading = name === undefined || name === "" ? t("pages.playgroundChat") : name;
  const chat = (closed: boolean) => (
    <PlaygroundChat slug={slug} instanceId={id} staff={staff} readOnly={closed} panel tools={tools} testId="playground-panel-chat" />
  );
  const converted = instance?.kind === "issue" && instance.issue_key !== "";
  let body: ReactNode;
  if (instance === null) {
    const missing = error instanceof ApiError && error.status === 404;
    body = error === undefined ? <LoadingLine testId="playground-panel-loading">{t("playgrounds.page.loadingPage")}</LoadingLine>
      : <InlineAlert severity={missing ? "warning" : "error"} testId="playground-panel-error">{t(missing ? "playgrounds.panel.notFound" : "playgrounds.page.loadError")}</InlineAlert>;
  } else if (converted) {
    body = (
      <>
        <InlineAlert severity="info" testId="playground-panel-converted">
          {t("playgrounds.panel.converted")}{" "}
          <Link component={RouterLink} to={issuePath(instance.issue_key, "issue")}>{instance.issue_key}</Link>
        </InlineAlert>
        {chat(true)}
      </>
    );
  } else if (instance.kind !== "playground") {
    body = <InlineAlert severity="warning" testId="playground-panel-error">{t("playgrounds.panel.notFound")}</InlineAlert>;
  } else {
    const kept = isKept(instance);
    body = (
      <>
        {kept && <InlineAlert severity="info" testId="playground-panel-kept">{t("playgrounds.panel.kept")}</InlineAlert>}
        {!kept && signedOut && (
          <InlineAlert severity="warning" testId="playground-panel-signed-out">
            {t("playgrounds.panel.signedOut")}{" "}
            <Link component={RouterLink} to={`/login?next=${encodeURIComponent(page)}`}>{t("auth.signIn")}</Link>
          </InlineAlert>
        )}
        {chat(kept)}
      </>
    );
  }

  // `overflowWrap`: a long link or path breaks rather than widening the panel; a wide table keeps its own scroll.
  return (
    <Box component="main" aria-label={heading} onClickCapture={openInTab} sx={{ display: "flex", flexDirection: "column", gap: 2, minWidth: 0, minHeight: "100vh", p: 1.5, overflowWrap: "break-word", bgcolor: "background.default", color: "text.primary" }} data-testid="playground-panel">
      <title>{`${heading} — ${t("app.brandText")}`}</title>
      <Stack component="header" direction="row" sx={{ alignItems: "center", gap: 1, minWidth: 0 }}>
        <Typography variant="subtitle1" component="h1" noWrap dir="auto" sx={{ fontWeight: 700, minWidth: 0 }}>{heading}</Typography>
        {instance !== null && !converted && <StateBadge state={STATE_BADGE[instance.state]} label={t(`instances.state.${instance.state}`)} size="small" testId="playground-panel-state" />}
        <Box sx={{ flexGrow: 1 }} />
        <IconAction label={t("playgrounds.panel.openPage")} link={{ component: RouterLink, to: page }} testId="playground-panel-page"><OpenInNewRoundedIcon fontSize="small" /></IconAction>
      </Stack>
      <DatabaseDownBanner />
      <InstanceBanner />
      {body}
    </Box>
  );
}
