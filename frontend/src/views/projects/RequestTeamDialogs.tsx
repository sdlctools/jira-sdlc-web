import { useState } from "react";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";

import { getStations, type Station } from "../../api/stations";
import { getTeams, type TeamRef } from "../../api/teams";
import { FormDialog } from "../../design-system/components/dialogs";
import { InlineAlert } from "../../design-system/components/feedback";
import { CheckboxField, SelectField } from "../../design-system/components/forms";
import { LoadingLine } from "../../design-system/components/states";
import { useLoad } from "../shared/useLoad";

type PlanProps = {
  onClose: () => void;
  /** The team picked for this station: a team's id, or null for none (no default team: the built-in default). */
  onPlan: (team: number | null) => void;
  testId: string;
};

/** A station's row in the dialog: this one, or another (phase 1: shown, not pickable). */
type Row = { key: string; name: string; here: boolean };

/**
 * **Plan it** (JSW-61): where the request is planned and with which team. Every station is listed, this one first, each
 * with a box to tick and a team preset to its default; in phase 1 only this station can be ticked, the others say
 * "needs N3". Mounted when opened: the teams and the stations are read then. The stations' read failing leaves this
 * one only.
 */
export function PlanRequestDialog({ onClose, onPlan, testId }: PlanProps) {
  const { t } = useTranslation();
  const loaded = useLoad(() => Promise.all([getTeams(), getStations().catch(() => null)]), "plan-dialog");
  const [ticked, setTicked] = useState(true);
  const [picked, setPicked] = useState<string | null>(null);
  const teams = loaded.data?.[0];
  const stations = loaded.data?.[1];
  // Preset to the station's default team; "" when it has none (the built-in default).
  const team = picked ?? (teams?.default == null ? "" : String(teams.default));
  const rows: Row[] = teams === undefined ? [] : [
    { key: "here", name: teams.station, here: true },
    ...(stations?.stations ?? []).filter((s: Station) => !s.hub).map((s) => ({ key: `station-${s.id}`, name: s.name, here: false })),
  ];

  return (
    <FormDialog
      open
      onClose={onClose}
      onSubmit={() => onPlan(team === "" ? null : Number(team))}
      title={t("backlog.request.planDialog.title")}
      submitLabel={t("backlog.request.planDialog.submit")}
      cancelLabel={t("register.cancel")}
      submitDisabled={teams === undefined || !ticked}
      submitNote={teams !== undefined && !ticked ? t("backlog.request.planDialog.pickOne") : undefined}
      width="sm"
      testId={testId}
    >
      <Stack sx={{ gap: 2 }}>
        <Typography variant="body2">{t("backlog.request.planDialog.intro")}</Typography>
        {loaded.loading && <LoadingLine testId={`${testId}-loading`}>{t("backlog.request.planDialog.loading")}</LoadingLine>}
        {!loaded.loading && teams === undefined && (
          <InlineAlert severity="error" testId={`${testId}-error`}>{t("backlog.request.planDialog.error")}</InlineAlert>
        )}
        {teams !== undefined && stations === null && (
          <InlineAlert severity="warning" testId={`${testId}-stations-error`}>{t("backlog.request.planDialog.stationsError")}</InlineAlert>
        )}
        {teams !== undefined && (
          <Box component="fieldset" sx={{ border: 0, m: 0, p: 0, minWidth: 0 }}>
            <Typography component="legend" variant="subtitle2" sx={{ mb: 1 }}>{t("backlog.request.planDialog.stations")}</Typography>
            <Stack sx={{ gap: 1.5 }}>
              {rows.map((row) => (
                <Box
                  key={row.key}
                  data-testid={`${testId}-${row.key}`}
                  sx={{ display: "grid", gap: 1, gridTemplateColumns: { xs: "1fr", sm: "1fr 1fr" }, alignItems: "start", border: 1, borderColor: "divider", borderRadius: 1, p: 1.5 }}
                >
                  <CheckboxField
                    label={row.here ? t("backlog.request.planDialog.thisStation", { station: row.name }) : row.name}
                    checked={row.here && ticked}
                    onChange={setTicked}
                    disabled={!row.here}
                    help={row.here ? undefined : t("backlog.request.planDialog.needsN3")}
                    testId={`${testId}-${row.key}-pick`}
                  />
                  {row.here ? (
                    <SelectField
                      label={t("backlog.request.planDialog.team", { station: row.name })}
                      value={team}
                      onChange={setPicked}
                      // Without a default team, none sent means the built-in default; with one, it means that team.
                      emptyOption={teams.default === null ? t("backlog.request.planDialog.builtin") : undefined}
                      options={teams.teams.map((one) => ({ value: String(one.id), label: one.name }))}
                      disabled={!ticked}
                      optionDir="ltr"
                      fullWidth
                      testId={`${testId}-${row.key}-team`}
                    />
                  ) : (
                    <SelectField
                      label={t("backlog.request.planDialog.team", { station: row.name })}
                      value=""
                      onChange={() => undefined}
                      emptyOption={t("backlog.request.planDialog.needsN3")}
                      options={[]}
                      disabled
                      fullWidth
                      testId={`${testId}-${row.key}-team`}
                    />
                  )}
                </Box>
              ))}
            </Stack>
          </Box>
        )}
      </Stack>
    </FormDialog>
  );
}

type ChangeProps = {
  /** The request's team now; null: none (the station's default, else the built-in default). */
  current: TeamRef | null;
  onClose: () => void;
  onChange: (team: number) => void;
  testId: string;
};

/**
 * **Change a request's team** (JSW-61), for a `planning` or `planned` one: its runs not queued yet take the new team's
 * profiles; a run already queued or running keeps its own. Mounted when opened.
 */
export function ChangeTeamDialog({ current, onClose, onChange, testId }: ChangeProps) {
  const { t } = useTranslation();
  const loaded = useLoad(() => getTeams(), "change-team-dialog");
  const [picked, setPicked] = useState<string | null>(null);
  const value = picked ?? (current === null ? "" : String(current.id));
  return (
    <FormDialog
      open
      onClose={onClose}
      onSubmit={() => onChange(Number(value))}
      title={t("backlog.request.team.changeTitle")}
      submitLabel={t("backlog.request.team.changeSubmit")}
      cancelLabel={t("register.cancel")}
      submitDisabled={loaded.data === undefined || value === "" || Number(value) === current?.id}
      testId={testId}
    >
      <Stack sx={{ gap: 2 }}>
        <Typography variant="body2">{t("backlog.request.team.changeIntro")}</Typography>
        {loaded.loading && <LoadingLine testId={`${testId}-loading`}>{t("backlog.request.planDialog.loading")}</LoadingLine>}
        {!loaded.loading && loaded.data === undefined && (
          <InlineAlert severity="error" testId={`${testId}-error`}>{t("backlog.request.planDialog.error")}</InlineAlert>
        )}
        {loaded.data !== undefined && (
          <SelectField
            label={t("backlog.request.team.label")}
            value={value}
            onChange={setPicked}
            options={loaded.data.teams.map((one) => ({ value: String(one.id), label: one.name }))}
            optionDir="ltr"
            fullWidth
            testId={`${testId}-team`}
          />
        )}
      </Stack>
    </FormDialog>
  );
}
