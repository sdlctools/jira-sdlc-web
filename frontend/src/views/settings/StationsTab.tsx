import { useState } from "react";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import AddRoundedIcon from "@mui/icons-material/AddRounded";

import { refusalText } from "../../api/client";
import {
  addStation, checkStation, getStations, removeStation, repairStation, setStationWebUrl,
  type Station, type StationHealth, type Stations, type StationKind, type StationTokenState,
} from "../../api/stations";
import { ConfirmDialog, FormDialog } from "../../design-system/components/dialogs";
import { InlineAlert, StateBadge, useSnackbar, type StateBadgeState } from "../../design-system/components/feedback";
import { SelectField, TextInputField } from "../../design-system/components/forms";
import { DataTable, type DataTableColumn } from "../../design-system/patterns/tables";
import { useIsStaff } from "../auth/AuthProvider";
import { ofFamilies, useEventRefresh } from "../shared/useEventRefresh";
import { useLoad } from "../shared/useLoad";

type Column = "name" | "kind" | "version" | "health" | "seen" | "pull" | "token" | "runs" | "actions";
type Draft = { name: string; kind: StationKind; url: string; code: string; web_url: string };

const HEALTH: Record<Exclude<StationHealth, "">, StateBadgeState> = { ok: "done", down: "failed", refused: "failed" };
const TOKEN: Record<StationTokenState, StateBadgeState> = {
  live: "done", expires_soon: "waiting", expired: "failed", missing: "failed", unknown: "idle", none: "idle",
};
const EMPTY: Draft = { name: "", kind: "pc", url: "", code: "", web_url: "" };

/** Its pull (JSW-46): stopped (it doesn't retry), stale (no answer for a while), or pulling. */
const pullState = (s: Station): "stopped" | "stale" | "pulling" => (s.pull_stopped ? "stopped" : s.stale ? "stale" : "pulling");
const PULL: Record<ReturnType<typeof pullState>, StateBadgeState> = { pulling: "done", stale: "waiting", stopped: "failed" };

/**
 * **Settings → Stations** (`/settings/stations`, JSW-45): the stations this hub reads, the hub itself first. A station
 * is an entry point URL and a token: staff add one with the start code of a station session made on the station's own
 * Settings → Agents; the hub trades it and keeps the token in a file, never shown. Each row says the version handshake
 * (a mismatch with its reason, never hidden), health, last seen, the token's expiry ("expires soon", "expired:
 * re-pair") and its live runs. Re-pair takes a new code; remove deletes the row and the token file.
 *
 * N1 (JSW-46): each row also says its pull, the hub's read-only copies of its events and runs: pulling, stale (no answer
 * for a while: its copied runs show stale too) or stopped (its token or a version mismatch, with the reason; a re-pair
 * or a clean check starts it again), with the last answer and the cursor. Its web address (optional: its UI as this
 * browser reaches it) is where a copied run's link opens.
 */
export default function StationsTab() {
  const { t, i18n } = useTranslation();
  const staff = useIsStaff();
  const snackbar = useSnackbar();
  const loaded = useLoad(() => getStations(), "stations");
  const [latest, setLatest] = useState<Stations | null>(null);
  const refresh = () => getStations().then(setLatest, () => undefined);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [repairing, setRepairing] = useState<{ station: Station; code: string } | null>(null);
  const [removing, setRemoving] = useState<Station | null>(null);
  const [editing, setEditing] = useState<{ station: Station; web_url: string } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const data = latest ?? loaded.data;
  const when = (v: string | null) => (v ? new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium", timeStyle: "short" }).format(new Date(v)) : "—");

  // A check (the schedule's or another tab's), an add, a re-pair or a removal: read the list again.
  useEventRefresh(ofFamilies(["station."]), () => void refresh(), { active: false, fallbackMs: 60_000 });

  const act = async (what: string, work: () => Promise<void>) => {
    setBusy(what);
    setError(null);
    try {
      await work();
      await refresh();
    } catch (cause) {
      setError(refusalText(cause));
    } finally {
      setBusy(null);
    }
  };

  const add = () => draft && act("add", async () => {
    const { station } = await addStation({ ...draft, name: draft.name.trim(), url: draft.url.trim(), code: draft.code.trim(), web_url: draft.web_url.trim() });
    setDraft(null);
    snackbar.show({ message: t("settings.stations.added", { name: station.name }), severity: "success", testId: "stations-added" });
  });

  const repair = () => repairing && act("repair", async () => {
    const { station } = await repairStation(repairing.station.id as number, repairing.code.trim());
    setRepairing(null);
    snackbar.show({ message: t("settings.stations.repaired", { name: station.name }), severity: "success", testId: "stations-repaired" });
  });

  const remove = () => removing && act("remove", async () => {
    await removeStation(removing.id as number);
    snackbar.show({ message: t("settings.stations.removed", { name: removing.name }), severity: "success", testId: "stations-removed" });
    setRemoving(null);
  });

  const saveWebUrl = () => editing && act("web", async () => {
    const { station } = await setStationWebUrl(editing.station.id as number, editing.web_url.trim());
    setEditing(null);
    snackbar.show({ message: t("settings.stations.webSaved", { name: station.name }), severity: "success", testId: "stations-web-saved" });
  });

  const check = (station: Station) => act(`check-${station.id}`, async () => {
    await checkStation(station.id as number);
  });

  const columns: DataTableColumn<Station, Column>[] = [
    {
      id: "name", header: t("settings.stations.columns.name"),
      render: (s) => (
        <Stack sx={{ gap: 0.25 }}>
          <Box component="span" dir="ltr" sx={{ fontWeight: 600 }}>{s.hub ? t("settings.stations.hub") : s.name}</Box>
          <Box component="span" dir="ltr" sx={{ fontFamily: "monospace", fontSize: "caption.fontSize", color: "text.secondary", overflowWrap: "anywhere" }}>{s.url}</Box>
          {s.session && <Box component="span" dir="ltr" sx={{ fontSize: "caption.fontSize", color: "text.secondary" }}>{s.session}</Box>}
          {s.web_url && (
            <Box component="span" dir="ltr" sx={{ fontSize: "caption.fontSize", color: "text.secondary", overflowWrap: "anywhere" }} data-testid={`station-${s.name}-web`}>
              {t("settings.stations.webShown", { url: s.web_url })}
            </Box>
          )}
          {s.refusal && (
            <Box component="span" dir="auto" sx={{ fontSize: "caption.fontSize", color: "error.main" }} data-testid={`station-${s.name}-refusal`}>{s.refusal}</Box>
          )}
        </Stack>
      ),
    },
    { id: "kind", header: t("settings.stations.columns.kind"), render: (s) => t(`settings.stations.kinds.${s.kind}`) },
    {
      id: "version", header: t("settings.stations.columns.version"), dir: "ltr",
      render: (s) => (s.api_version === null ? "—" : `api ${s.api_version} · events ${s.events_version ?? "?"}`),
    },
    {
      id: "health", header: t("settings.stations.columns.health"),
      render: (s) => (s.health === ""
        ? t("settings.stations.health.unchecked")
        : <StateBadge state={HEALTH[s.health]} label={t(`settings.stations.health.${s.health}`)} size="small" testId={`station-${s.name}-health`} />),
    },
    { id: "seen", header: t("settings.stations.columns.seen"), render: (s) => when(s.last_seen_at) },
    {
      id: "pull", header: t("settings.stations.columns.pull"),
      render: (s) => (s.hub ? t("settings.stations.pullHub") : (
        <Stack sx={{ gap: 0.25, alignItems: "flex-start" }}>
          <StateBadge state={PULL[pullState(s)]} label={t(`settings.stations.pull.${pullState(s)}`)} size="small" testId={`station-${s.name}-pull`} />
          <Box component="span" sx={{ fontSize: "caption.fontSize", color: "text.secondary" }}>
            {t("settings.stations.pulled", { when: when(s.pulled_at), cursor: s.cursor ?? 0 })}
          </Box>
          {(s.pull_stopped || s.pull_error) && (
            <Box component="span" dir="auto" sx={{ fontSize: "caption.fontSize", color: s.pull_stopped ? "error.main" : "text.secondary" }} data-testid={`station-${s.name}-pull-reason`}>
              {s.pull_stopped || s.pull_error}
            </Box>
          )}
        </Stack>
      )),
    },
    {
      id: "token", header: t("settings.stations.columns.token"),
      render: (s) => (s.hub ? t("settings.stations.tokenNone") : (
        <Stack sx={{ gap: 0.25, alignItems: "flex-start" }}>
          <StateBadge state={TOKEN[s.token_state]} label={t(`settings.stations.token.${s.token_state}`)} size="small" testId={`station-${s.name}-token`} />
          {s.token_expires_at && (
            <Box component="span" sx={{ fontSize: "caption.fontSize", color: "text.secondary" }}>{t("settings.stations.until", { when: when(s.token_expires_at) })}</Box>
          )}
        </Stack>
      )),
    },
    { id: "runs", header: t("settings.stations.columns.runs"), render: (s) => (s.live_runs === null ? "—" : String(s.live_runs)) },
    {
      id: "actions", header: t("settings.stations.columns.actions"),
      render: (s) => (s.hub || !staff ? null : (
        <Stack direction="row" sx={{ gap: 0.5, flexWrap: "wrap" }}>
          <Button size="small" onClick={() => void check(s)} disabled={busy !== null} aria-label={t("settings.stations.checkOne", { name: s.name })} data-testid={`station-${s.name}-check`}>
            {t("settings.stations.check")}
          </Button>
          <Button size="small" onClick={() => { setError(null); setEditing({ station: s, web_url: s.web_url }); }} aria-label={t("settings.stations.webOne", { name: s.name })} data-testid={`station-${s.name}-web-edit`}>
            {t("settings.stations.web")}
          </Button>
          <Button size="small" onClick={() => { setError(null); setRepairing({ station: s, code: "" }); }} aria-label={t("settings.stations.repairOne", { name: s.name })} data-testid={`station-${s.name}-repair`}>
            {t("settings.stations.repair")}
          </Button>
          <Button size="small" color="error" onClick={() => { setError(null); setRemoving(s); }} aria-label={t("settings.stations.removeOne", { name: s.name })} data-testid={`station-${s.name}-remove`}>
            {t("settings.stations.remove")}
          </Button>
        </Stack>
      )),
    },
  ];

  const open = error !== null && draft === null && repairing === null && removing === null && editing === null;

  return (
    <Paper variant="outlined" data-testid="stations-tab" sx={{ p: 3 }}>
      <Stack spacing={2}>
        <Stack direction="row" sx={{ alignItems: "center", gap: 2, flexWrap: "wrap" }}>
          <Typography variant="body2" sx={{ color: "text.secondary", flex: 1, minWidth: 240 }}>{t("settings.stations.intro")}</Typography>
          {staff && (
            <Button variant="outlined" startIcon={<AddRoundedIcon />} onClick={() => { setError(null); setDraft(EMPTY); }} data-testid="stations-new">
              {t("settings.stations.new")}
            </Button>
          )}
        </Stack>
        {!staff && <InlineAlert severity="info" testId="stations-staff-only">{t("settings.stations.staffOnly")}</InlineAlert>}
        {loaded.error !== undefined && <InlineAlert severity="error" testId="stations-error">{t("settings.stations.error")}</InlineAlert>}
        {open && (
          <InlineAlert severity="error" title={t("settings.stations.refused")} testId="stations-refused"><span dir="auto">{error}</span></InlineAlert>
        )}
        <DataTable<Station, Column>
          columns={columns}
          rows={data?.stations ?? []}
          rowId={(s) => (s.hub ? "hub" : String(s.id))}
          loading={loaded.loading}
          loadingLabel={t("settings.stations.loading")}
          emptyLabel={t("settings.stations.empty")}
          density="dense"
          ariaLabel={t("nav.settingsStations")}
          testId="stations-table"
        />
        <Typography variant="caption" sx={{ color: "text.secondary" }}>{t("settings.stations.firewall")}</Typography>
      </Stack>
      <FormDialog
        open={draft !== null}
        onClose={() => setDraft(null)}
        onSubmit={() => void add()}
        title={t("settings.stations.newTitle")}
        submitLabel={t("settings.stations.add")}
        cancelLabel={t("register.cancel")}
        submitDisabled={draft === null || !draft.name.trim() || !draft.url.trim() || !draft.code.trim()}
        busy={busy === "add"}
        testId="stations-form"
      >
        {draft !== null && (
          <Stack sx={{ gap: 2 }}>
            <Typography variant="body2">{t("settings.stations.newIntro")}</Typography>
            {error !== null && (
              <InlineAlert severity="error" title={t("settings.stations.refused")} testId="stations-form-refused"><span dir="auto">{error}</span></InlineAlert>
            )}
            <TextInputField
              label={t("settings.stations.fields.name")}
              value={draft.name}
              onChange={(name) => setDraft({ ...draft, name })}
              helperText={t("settings.stations.help.name")}
              dir="ltr"
              testId="stations-form-name"
            />
            <SelectField
              label={t("settings.stations.fields.kind")}
              value={draft.kind}
              onChange={(kind) => setDraft({ ...draft, kind: kind as StationKind })}
              options={(data?.kinds ?? [{ kind: "pc" as const, offered: true }]).map((k) => ({
                value: k.kind,
                label: k.offered ? t(`settings.stations.kinds.${k.kind}`) : t("settings.stations.notOffered", { kind: t(`settings.stations.kinds.${k.kind}`) }),
                disabled: !k.offered,
              }))}
              fullWidth
              testId="stations-form-kind"
            />
            <TextInputField
              label={t("settings.stations.fields.url")}
              value={draft.url}
              onChange={(url) => setDraft({ ...draft, url })}
              helperText={t("settings.stations.help.url")}
              placeholder="http://10.0.0.3:8590"
              dir="ltr"
              monospace
              testId="stations-form-url"
            />
            <TextInputField
              label={t("settings.stations.fields.code")}
              value={draft.code}
              onChange={(code) => setDraft({ ...draft, code })}
              helperText={t("settings.stations.help.code")}
              dir="ltr"
              monospace
              testId="stations-form-code"
            />
            <TextInputField
              label={t("settings.stations.fields.web")}
              value={draft.web_url}
              onChange={(web_url) => setDraft({ ...draft, web_url })}
              helperText={t("settings.stations.help.web")}
              placeholder="http://10.0.0.3:8790"
              dir="ltr"
              monospace
              testId="stations-form-web"
            />
          </Stack>
        )}
      </FormDialog>
      <FormDialog
        open={repairing !== null}
        onClose={() => setRepairing(null)}
        onSubmit={() => void repair()}
        title={t("settings.stations.repairTitle", { name: repairing?.station.name ?? "" })}
        submitLabel={t("settings.stations.repair")}
        cancelLabel={t("register.cancel")}
        submitDisabled={repairing === null || !repairing.code.trim()}
        busy={busy === "repair"}
        testId="stations-repair"
      >
        {repairing !== null && (
          <Stack sx={{ gap: 2 }}>
            <Typography variant="body2">{t("settings.stations.repairIntro")}</Typography>
            {error !== null && (
              <InlineAlert severity="error" title={t("settings.stations.refused")} testId="stations-repair-refused"><span dir="auto">{error}</span></InlineAlert>
            )}
            <TextInputField
              label={t("settings.stations.fields.code")}
              value={repairing.code}
              onChange={(code) => setRepairing({ ...repairing, code })}
              helperText={t("settings.stations.help.code")}
              dir="ltr"
              monospace
              testId="stations-repair-code"
            />
          </Stack>
        )}
      </FormDialog>
      <FormDialog
        open={editing !== null}
        onClose={() => setEditing(null)}
        onSubmit={() => void saveWebUrl()}
        title={t("settings.stations.webTitle", { name: editing?.station.name ?? "" })}
        submitLabel={t("settings.stations.webSave")}
        cancelLabel={t("register.cancel")}
        busy={busy === "web"}
        testId="stations-web"
      >
        {editing !== null && (
          <Stack sx={{ gap: 2 }}>
            <Typography variant="body2">{t("settings.stations.webIntro")}</Typography>
            {error !== null && (
              <InlineAlert severity="error" title={t("settings.stations.refused")} testId="stations-web-refused"><span dir="auto">{error}</span></InlineAlert>
            )}
            <TextInputField
              label={t("settings.stations.fields.web")}
              value={editing.web_url}
              onChange={(web_url) => setEditing({ ...editing, web_url })}
              helperText={t("settings.stations.help.web")}
              placeholder="http://10.0.0.3:8790"
              dir="ltr"
              monospace
              testId="stations-web-url"
            />
          </Stack>
        )}
      </FormDialog>
      <ConfirmDialog
        open={removing !== null}
        onClose={() => setRemoving(null)}
        onConfirm={() => void remove()}
        title={t("settings.stations.removeTitle", { name: removing?.name ?? "" })}
        message={error ?? t("settings.stations.removeIntro")}
        confirmLabel={t("settings.stations.remove")}
        cancelLabel={t("register.cancel")}
        tone="destructive"
        busy={busy === "remove"}
        testId="stations-remove"
      />
    </Paper>
  );
}
