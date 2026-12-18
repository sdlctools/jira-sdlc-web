import { useState } from "react";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Link from "@mui/material/Link";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import MonitorHeartRoundedIcon from "@mui/icons-material/MonitorHeartRounded";
import OpenInNewRoundedIcon from "@mui/icons-material/OpenInNewRounded";
import RefreshRoundedIcon from "@mui/icons-material/RefreshRounded";

import { refusalText } from "../../api/client";
import type { Instance, InstanceService } from "../../api/types";
import { refreshInstances } from "../../api/workspace";
import { visuallyHidden } from "../../design-system/components/a11y";
import { InlineAlert } from "../../design-system/components/feedback";
import { IconAction } from "../../design-system/components/toolbars";
import type { When } from "./instanceState";

/** Each state's colour: the palette's, so it follows light and dark. */
const DOT: Record<InstanceService["state"], string> = {
  answering: "success.main",
  running: "info.main",
  down: "error.main",
  unknown: "text.disabled",
};

/** A URL as shown: its host and port and path, the scheme left out (the link opens the whole of it). */
const shortUrl = (url: string) => url.replace(/^https?:\/\//, "").replace(/\/$/, "");

/**
 * **A playground's Services block** (round 2 of idea 45): always in view above the side panel's tabs. One row per
 * service of its instance, in `./stack status`'s order (the server reads them, `core.instances.services`): a health
 * dot with its word, the name (the instance's app marked), its page as a link that opens a new tab (its health check
 * beside it when that is another URL), and its port or pid. When it was read, and Read again (staff: the project's
 * instances synced now, the page following on its events).
 */
export default function PlaygroundServices({ slug, instance, staff, when, testId }: {
  slug: string; instance: Instance; staff: boolean; when: When; testId: string;
}) {
  const { t } = useTranslation();
  const [asking, setAsking] = useState(false);
  const [refused, setRefused] = useState<string | null>(null);
  const services = instance.services ?? [];
  const reread = () => {
    setAsking(true);
    setRefused(null);
    refreshInstances(slug).then(() => undefined, (cause: unknown) => setRefused(refusalText(cause))).finally(() => setAsking(false));
  };
  return (
    <Paper variant="outlined" component="section" aria-labelledby={`${testId}-title`} data-testid={testId} sx={{ borderRadius: 2, px: 2, py: 1.5, minWidth: 0 }}>
      <Stack direction="row" sx={{ alignItems: "center", gap: 1, mb: 0.5 }}>
        <Typography variant="subtitle2" component="h2" id={`${testId}-title`}>{t("playgrounds.services.title")}</Typography>
        <Typography variant="caption" sx={{ color: "text.secondary" }} data-testid={`${testId}-read-at`}>
          {t("playgrounds.services.readAt", { when: when(instance.checked_at) })}
        </Typography>
        <Box sx={{ flexGrow: 1 }} />
        <IconAction label={t("playgrounds.services.refresh")} onClick={reread} disabled={!staff || asking} edge="end" testId={`${testId}-refresh`}>
          <RefreshRoundedIcon fontSize="small" />
        </IconAction>
      </Stack>
      {refused !== null && (
        <InlineAlert severity="error" title={t("playgrounds.services.refreshError")} testId={`${testId}-refused`}><span dir="auto">{refused}</span></InlineAlert>
      )}
      {instance.state !== "running" && (
        <Typography variant="caption" component="p" sx={{ color: "text.secondary", m: 0, mb: 0.5 }} data-testid={`${testId}-not-running`}>
          {t("playgrounds.services.notRunning")}
        </Typography>
      )}
      {services.length === 0 ? (
        <Typography variant="body2" sx={{ color: "text.secondary" }} data-testid={`${testId}-none`}>{t("playgrounds.services.none")}</Typography>
      ) : (
        <Box component="ul" aria-label={t("playgrounds.services.title")} sx={{ listStyle: "none", m: 0, p: 0 }}>
          {services.map((s) => <ServiceRow key={s.name} service={s} testId={`${testId}-${s.name}`} />)}
        </Box>
      )}
    </Paper>
  );
}

function ServiceRow({ service: s, testId }: { service: InstanceService; testId: string }) {
  const { t } = useTranslation();
  const state = t(`playgrounds.services.state.${s.state}`);
  const health = s.health_url !== "" && s.health_url !== s.url;
  return (
    <Box
      component="li"
      data-testid={testId}
      data-state={s.state}
      sx={{
        display: "grid",
        gridTemplateColumns: "12px minmax(64px, auto) minmax(0, 1fr) auto",
        alignItems: "center",
        columnGap: 1.25,
        py: 0.5,
        px: 0.75,
        mx: -0.75,
        borderRadius: 1,
        ...(s.primary && { bgcolor: "action.hover" }),
      }}
    >
      <Box component="span" title={state} sx={{ width: 10, height: 10, borderRadius: "50%", bgcolor: DOT[s.state], justifySelf: "center" }}>
        <Box component="span" sx={visuallyHidden}>{state}</Box>
      </Box>
      <Stack direction="row" component="span" sx={{ alignItems: "center", gap: 0.75, minWidth: 0 }}>
        <Typography variant="body2" component="span" dir="ltr" sx={{ fontWeight: s.primary ? 700 : 500 }}>{s.name}</Typography>
        {s.primary && (
          <Typography variant="caption" component="span" sx={{ px: 0.75, borderRadius: 1, bgcolor: "primary.main", color: "primary.contrastText", fontWeight: 600, lineHeight: 1.6 }}>
            {t("playgrounds.services.app")}
          </Typography>
        )}
      </Stack>
      <Stack direction="row" component="span" sx={{ alignItems: "center", gap: 0.5, minWidth: 0 }}>
        {s.url !== "" && (
          <Link
            href={s.url}
            target="_blank"
            rel="noreferrer"
            dir="ltr"
            aria-label={t("playgrounds.services.open", { name: s.name, url: s.url })}
            data-testid={`${testId}-link`}
            sx={{ display: "inline-flex", alignItems: "center", gap: 0.5, minWidth: 0, typography: "body2", fontWeight: s.primary ? 600 : 400 }}
          >
            <Box component="span" sx={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{shortUrl(s.url)}</Box>
            <OpenInNewRoundedIcon sx={{ fontSize: 14, flex: "none" }} />
          </Link>
        )}
        {health && (
          <Link
            href={s.health_url}
            target="_blank"
            rel="noreferrer"
            title={s.health_url}
            aria-label={t("playgrounds.services.health", { name: s.name, url: s.health_url })}
            data-testid={`${testId}-health`}
            sx={{ display: "inline-flex", color: "text.secondary", flex: "none" }}
          >
            <MonitorHeartRoundedIcon sx={{ fontSize: 16 }} />
          </Link>
        )}
      </Stack>
      <Typography variant="caption" dir="ltr" sx={{ fontFamily: "monospace", color: "text.secondary", whiteSpace: "nowrap" }} data-testid={`${testId}-where`}>
        {s.port !== null ? `:${s.port}` : s.pid !== null ? t("playgrounds.services.pid", { pid: s.pid }) : ""}
      </Typography>
    </Box>
  );
}
