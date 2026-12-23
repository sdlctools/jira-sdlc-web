import { useState } from "react";
import { useTranslation } from "react-i18next";
import Button from "@mui/material/Button";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import AddRoundedIcon from "@mui/icons-material/AddRounded";

import { refusalText } from "../../api/client";
import {
  addStation, checkStation, getStations, removeStation, repairStation, setStationWebUrl,
  type Station, type Stations, type StationKind,
} from "../../api/stations";
import { ConfirmDialog, FormDialog } from "../../design-system/components/dialogs";
import { InlineAlert, useSnackbar } from "../../design-system/components/feedback";
import { SelectField, TextInputField } from "../../design-system/components/forms";
import { useIsStaff } from "../auth/AuthProvider";
import { ofFamilies, useEventRefresh } from "../shared/useEventRefresh";
import { useLoad } from "../shared/useLoad";
import StationCard from "./StationCard";

type Draft = { name: string; kind: StationKind; url: string; code: string; web_url: string };

const EMPTY: Draft = { name: "", kind: "pc", url: "", code: "", web_url: "" };

/**
 * **Settings → Stations** (`/settings/stations`, JSW-45): the stations this hub reads, the hub itself first. A station
 * is an entry point URL and a token: staff add one with the start code of a station session made on the station's own
 * Settings → Agents; the hub trades it and keeps the token in a file, never shown. Each is a card (`StationCard`), so
 * its actions are in sight at any width: **ready** or the first reason it isn't, how far its code is from this hub's,
 * its last update, its pairing (which renews itself while the hub reaches it), its copies (JSW-46) and its live runs.
 * Re-pair takes a new code; remove deletes the row and the token file. Its web address (optional: its UI as this browser
 * reaches it) is where a copied run's link opens.
 */
export default function StationsTab() {
  const { t } = useTranslation();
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

  // A check (the schedule's or another tab's), an add, a re-pair or a removal: read the list again.
  useEventRefresh(ofFamilies(["station."]), () => void refresh());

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
        {loaded.loading && !data && <Typography variant="body2" sx={{ color: "text.secondary" }}>{t("settings.stations.loading")}</Typography>}
        {data && (
          <Stack component="ul" aria-label={t("nav.settingsStations")} data-testid="stations-list" sx={{ gap: 2, m: 0, p: 0 }}>
            {data.stations.map((s) => (
              <StationCard
                key={s.hub ? "hub" : s.id}
                station={s}
                staff={staff}
                busy={busy !== null}
                onCheck={() => void check(s)}
                onWeb={() => { setError(null); setEditing({ station: s, web_url: s.web_url }); }}
                onRepair={() => { setError(null); setRepairing({ station: s, code: "" }); }}
                onRemove={() => { setError(null); setRemoving(s); }}
              />
            ))}
          </Stack>
        )}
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
