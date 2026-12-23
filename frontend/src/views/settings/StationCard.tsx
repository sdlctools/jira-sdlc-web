import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";

import type { Station, StationReadyState, StationRepo, StationTokenState } from "../../api/stations";
import { InlineAlert, StateBadge, type StateBadgeState } from "../../design-system/components/feedback";
import { KeyValueList, type KeyValueRow } from "../../design-system/components/lists";

const READY: Record<StationReadyState, StateBadgeState> = {
  ready: "done", off: "failed", unpaired: "failed", version: "waiting", dagster: "failed", update: "waiting", unchecked: "idle",
};
const TOKEN: Record<StationTokenState, StateBadgeState> = {
  live: "done", expires_soon: "waiting", expired: "failed", missing: "failed", unknown: "idle", none: "idle",
};
/** Its pull (JSW-46): stopped (it doesn't retry), stale (no answer for a while), or pulling. */
const pullState = (s: Station): "stopped" | "stale" | "pulling" => (s.pull_stopped ? "stopped" : s.stale ? "stale" : "pulling");
const PULL: Record<ReturnType<typeof pullState>, StateBadgeState> = { pulling: "done", stale: "waiting", stopped: "failed" };

export type StationCardProps = {
  station: Station;
  /** Its actions are staff's. */
  staff: boolean;
  /** An action is under way: no other check starts. */
  busy: boolean;
  onCheck: () => void;
  onWeb: () => void;
  onRepair: () => void;
  onRemove: () => void;
};

const Small = ({ children, color = "text.secondary", dir, testId }: { children: ReactNode; color?: string; dir?: "auto"; testId?: string }) => (
  <Box component="span" dir={dir} data-testid={testId} sx={{ display: "block", fontSize: "caption.fontSize", color, overflowWrap: "anywhere", unicodeBidi: "isolate" }}>
    {children}
  </Box>
);

/** Latin text that keeps its own order inside a mirrored line, which it stays at the start of. */
const Ltr = ({ children }: { children: ReactNode }) => <Box component="span" dir="ltr" sx={{ unicodeBidi: "isolate" }}>{children}</Box>;

/**
 * **One station** on Settings → Stations: its name and its actions on the first line (wrapped under the name when there
 * is no room beside it, so never out of sight), then whether it is **ready** (with a note when its code isn't this
 * hub's, which alone never makes it not ready) or the first reason it isn't with what to do about it, then its facts: its code against this hub's per repo, its last update, its pairing, its copies, its live
 * runs. The hub's own card has no ready line: it is what the others are compared with.
 */
export default function StationCard({ station: s, staff, busy, onCheck, onWeb, onRepair, onRemove }: StationCardProps) {
  const { t, i18n } = useTranslation();
  const when = (v: string | null) => (v ? new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium", timeStyle: "short" }).format(new Date(v)) : "—");
  const id = s.hub ? "hub" : s.name;
  // The station refuses it (revoked, or its session gone) though its date hasn't come.
  const refused = s.health === "refused" && s.token_state !== "expired" && s.token_state !== "missing";
  const state = s.ready?.state;

  const distance = (r: StationRepo) => {
    if (r.state === "behind") return t("settings.stations.code.behind", { count: r.behind ?? 0 });
    if (r.state === "ahead") return t("settings.stations.code.ahead", { count: r.ahead ?? 0 });
    if (r.state === "diverged") return t("settings.stations.code.diverged", { behind: r.behind, ahead: r.ahead });
    return t(`settings.stations.code.${r.state}`);
  };

  /** Beside Ready: its code isn't this hub's, over all its repos. It works all the same, so it is a note, not a reason. */
  const note = (): string => {
    const sum = (of: "behind" | "ahead") => s.repos.reduce((n, r) => n + (r[of] ?? 0), 0);
    const [behind, ahead] = [sum("behind"), sum("ahead")];
    if (s.repos.length === 0 || s.repos.some((r) => r.state === "unknown")) return t("settings.stations.code.differs");
    if (behind && ahead) return t("settings.stations.code.diverged", { behind, ahead });
    if (behind) return t("settings.stations.code.behind", { count: behind });
    return ahead ? t("settings.stations.code.ahead", { count: ahead }) : "";
  };

  /** The reason in the page's own words; the station's or the call's own words go under it. */
  const why = (): string => {
    if (state === "unpaired") {
      return s.token_state === "expired" ? t("settings.stations.why.expired", { when: when(s.token_expires_at) }) : t("settings.stations.why.unpaired");
    }
    if (state === "update") return t("settings.stations.why.update", { when: when(s.update?.at ?? null) });
    return state === undefined || state === "ready" ? "" : t(`settings.stations.why.${state}`);
  };

  const shown = s.ready?.detail ?? "";
  const code: KeyValueRow[] = [
    {
      id: "code", label: t("settings.stations.facts.code"),
      value: s.repos.length === 0 ? "—" : s.repos.map((r) => (
        <Box key={r.repo} component="span" sx={{ display: "block" }} data-testid={`station-${id}-repo-${r.repo}`}>
          <Ltr>{r.repo}{" "}<Box component="span" sx={{ fontFamily: "monospace", color: "text.secondary" }}>{r.commit}</Box></Ltr>
          {!s.hub && <>{" · "}<Box component="span" sx={{ fontWeight: r.state === "same" ? undefined : 600 }}>{distance(r)}</Box></>}
        </Box>
      )),
    },
    {
      id: "update", label: t("settings.stations.facts.update"),
      value: s.update === null ? t("settings.stations.updateNone") : (
        <>
          {t(s.update.ok ? "settings.stations.updateOk" : "settings.stations.updateFailed", { when: when(s.update.at) })}
          {!s.update.ok && s.update.reason !== shown && <Small dir="auto" color="error.main">{s.update.reason}</Small>}
        </>
      ),
    },
    { id: "version", label: t("settings.stations.facts.version"), value: s.api_version === null ? "—" : <Ltr>{`api ${s.api_version} · events ${s.events_version ?? "?"}`}</Ltr> },
  ];
  const link: KeyValueRow[] = s.hub ? [] : [
    {
      id: "pairing", label: t("settings.stations.facts.token"),
      value: (
        <>
          <StateBadge state={refused ? "failed" : TOKEN[s.token_state]} label={t(`settings.stations.token.${refused ? "refused" : s.token_state}`)} variant="text" size="small" testId={`station-${s.name}-token`} />
          {s.token_expires_at && (
            <Small>
              {t("settings.stations.until", { when: when(s.token_expires_at) })}
              {s.token_state === "live" && !refused && state !== "off" && !s.renew_error && s.repos.length > 0 && ` · ${t("settings.stations.renews")}`}
            </Small>
          )}
          {s.renew_error && <Small dir="auto" color="error.main" testId={`station-${s.name}-renew-error`}>{s.renew_error}</Small>}
        </>
      ),
    },
    {
      id: "copies", label: t("settings.stations.facts.pull"),
      value: (
        <>
          <StateBadge state={PULL[pullState(s)]} label={t(`settings.stations.pull.${pullState(s)}`)} variant="text" size="small" testId={`station-${s.name}-pull`} />
          <Small>{t("settings.stations.pulled", { when: when(s.pulled_at), cursor: s.cursor ?? 0 })}</Small>
          {(s.pull_stopped || s.pull_error) && state !== "unpaired" && (s.pull_stopped || s.pull_error) !== shown && (
            <Small dir="auto" color={s.pull_stopped ? "error.main" : "text.secondary"} testId={`station-${s.name}-pull-reason`}>{s.pull_stopped || s.pull_error}</Small>
          )}
        </>
      ),
    },
    { id: "seen", label: t("settings.stations.facts.seen"), value: when(s.last_seen_at) },
  ];
  const runs: KeyValueRow = { id: "runs", label: t("settings.stations.facts.runs"), value: s.live_runs === null ? "—" : String(s.live_runs) };

  return (
    <Paper component="li" variant="outlined" sx={{ p: 2, listStyle: "none", minWidth: 0 }} data-testid={`station-${id}`}>
      <Stack sx={{ gap: 1.5 }}>
        <Stack direction="row" sx={{ gap: 1, flexWrap: "wrap", alignItems: "flex-start", justifyContent: "space-between" }}>
          <Box sx={{ minWidth: 0, flex: "1 1 260px" }}>
            <Stack direction="row" sx={{ gap: 1, flexWrap: "wrap", alignItems: "center" }}>
              <Typography component="h2" variant="subtitle1" sx={{ fontWeight: 600 }}>
                <Box component="span" dir={s.hub ? undefined : "ltr"}>{s.hub ? t("settings.stations.hub") : s.name}</Box>
              </Typography>
              {state && <StateBadge state={READY[state]} label={t(`settings.stations.ready.${state}`)} size="small" testId={`station-${s.name}-ready`} />}
              {state === "ready" && note() && (
                <Typography component="span" variant="body2" sx={{ color: "text.secondary" }} data-testid={`station-${s.name}-note`}>{note()}</Typography>
              )}
            </Stack>
            <Small>
              <Ltr><Box component="span" sx={{ fontFamily: "monospace" }}>{s.url}</Box>{s.session && ` · ${s.session}`}</Ltr>
            </Small>
            {s.web_url && <Small testId={`station-${s.name}-web`}>{t("settings.stations.webShown", { url: s.web_url })}</Small>}
          </Box>
          {!s.hub && staff && (
            <Stack direction="row" sx={{ gap: 0.5, flexWrap: "wrap" }}>
              <Button size="small" variant={state === "unpaired" ? "contained" : "outlined"} onClick={onRepair} aria-label={t("settings.stations.repairOne", { name: s.name })} data-testid={`station-${s.name}-repair`}>
                {t("settings.stations.repair")}
              </Button>
              <Button size="small" onClick={onCheck} disabled={busy} aria-label={t("settings.stations.checkOne", { name: s.name })} data-testid={`station-${s.name}-check`}>
                {t("settings.stations.check")}
              </Button>
              <Button size="small" onClick={onWeb} aria-label={t("settings.stations.webOne", { name: s.name })} data-testid={`station-${s.name}-web-edit`}>
                {t("settings.stations.web")}
              </Button>
              <Button size="small" color="error" onClick={onRemove} aria-label={t("settings.stations.removeOne", { name: s.name })} data-testid={`station-${s.name}-remove`}>
                {t("settings.stations.remove")}
              </Button>
            </Stack>
          )}
        </Stack>
        {state && state !== "ready" && (
          <InlineAlert severity={READY[state] === "failed" ? "error" : READY[state] === "waiting" ? "warning" : "info"} testId={`station-${s.name}-why`}>
            {why()}
            {shown && <Small dir="auto" color="inherit" testId={`station-${s.name}-detail`}>{shown}</Small>}
          </InlineAlert>
        )}
        {s.refusal && state !== "unpaired" && s.refusal !== shown && <Small dir="auto" color="error.main" testId={`station-${s.name}-refusal`}>{s.refusal}</Small>}
        <Box sx={{ display: "grid", gap: 2, gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 360px), 1fr))", alignItems: "start" }}>
          <KeyValueList rows={s.hub ? [...code, runs] : code} testId={`station-${id}-facts`} />
          {link.length > 0 && <KeyValueList rows={[...link, runs]} testId={`station-${id}-link`} />}
        </Box>
      </Stack>
    </Paper>
  );
}
