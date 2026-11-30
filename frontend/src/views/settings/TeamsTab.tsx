import { useId, useState } from "react";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import AddRoundedIcon from "@mui/icons-material/AddRounded";

import { refusalText } from "../../api/client";
import { getProfiles, type WorkerProfile } from "../../api/profiles";
import { fieldErrors, type FieldErrors } from "../../api/setup";
import { createTeam, getTeams, TEAM_ROLES, updateTeam, type Team, type TeamRole, type Teams } from "../../api/teams";
import { FormDialog } from "../../design-system/components/dialogs";
import { SeatTable } from "../../design-system/components/charts";
import { InlineAlert, useSnackbar } from "../../design-system/components/feedback";
import { CheckboxField, SelectField, SettingsSection, TextInputField } from "../../design-system/components/forms";
import { KeyValueList } from "../../design-system/components/lists";
import { AnchoredMenu } from "../../design-system/components/menus";
import { LoadingLine } from "../../design-system/components/states";
import { useIsStaff } from "../auth/AuthProvider";
import { useUnsavedWorkGuard } from "../main/unsavedWork";
import { profileLabel } from "../projects/profileLabel";
import { builtinText, modelMark } from "../shared/teamText";
import { useLoad } from "../shared/useLoad";

/** A role's pick in a form: a profile's id, `""` for the built-in default. */
type Picks = Record<TeamRole, string>;

const picksOf = (team: Team | null): Picks =>
  Object.fromEntries(TEAM_ROLES.map((role) => [role, team?.roles[role] == null ? "" : String(team.roles[role].id)])) as Picks;
const asIds = (picks: Picks, roles: readonly TeamRole[]) =>
  Object.fromEntries(roles.map((role) => [role, picks[role] === "" ? null : Number(picks[role])]));

/** The dialog open: a new team, or a team's rename. */
type Dialog = { kind: "new"; name: string; picks: Picks; makeDefault: boolean } | { kind: "rename"; team: Team; name: string };

/**
 * **Settings → Teams** (`/settings/teams`, JSW-61): this station's teams, each a named set of worker profiles, one per
 * role (assigner, executor, reviewer, QA; unset: the built-in default's). A request picks its team at Plan it; a
 * request without one uses the station's default team, marked here, else the built-in default, shown read only at the
 * end. Staff create and rename teams, set their roles and pick or clear the default; anyone reads them. No delete in
 * phase 1.
 */
export default function TeamsTab() {
  const { t } = useTranslation();
  const staff = useIsStaff();
  const snackbar = useSnackbar();
  const [version, setVersion] = useState(0);
  const loaded = useLoad(() => Promise.all([getTeams(), getProfiles()]), `teams:${version}`);
  // Kept across a re-read (after a save), so the tab doesn't blink while it loads.
  const [shown, setShown] = useState<[Teams, { profiles: WorkerProfile[] }] | null>(null);
  if (loaded.data !== undefined && loaded.data !== shown) setShown(loaded.data);
  const data = loaded.data ?? shown;
  const [dialog, setDialog] = useState<Dialog | null>(null);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const reload = () => setVersion((v) => v + 1);
  const open = (next: Dialog) => {
    setErrors({});
    setError(null);
    setDialog(next);
  };

  const submit = async () => {
    if (dialog === null) return;
    setBusy(true);
    setErrors({});
    setError(null);
    try {
      if (dialog.kind === "new") {
        const made = await createTeam({ name: dialog.name.trim(), roles: asIds(dialog.picks, TEAM_ROLES), ...(dialog.makeDefault && { default: true }) });
        snackbar.show({ message: t("settings.teams.created", { name: made.name }), severity: "success", testId: "teams-saved" });
      } else {
        const renamed = await updateTeam(dialog.team.id, { name: dialog.name.trim() });
        snackbar.show({ message: t("settings.teams.saved", { name: renamed.name }), severity: "success", testId: "teams-saved" });
      }
      setDialog(null);
      reload();
    } catch (cause) {
      setErrors(fieldErrors(cause));
      setError(refusalText(cause));
    } finally {
      setBusy(false);
    }
  };

  const setDefault = async (team: Team, on: boolean) => {
    setError(null);
    try {
      await updateTeam(team.id, { default: on });
      snackbar.show({
        message: on ? t("settings.teams.defaultSet", { name: team.name }) : t("settings.teams.defaultCleared"),
        severity: "success",
        testId: "teams-default-saved",
      });
      reload();
    } catch (cause) {
      setError(refusalText(cause));
    }
  };

  if (data === null) {
    return loaded.error !== undefined
      ? <InlineAlert severity="error" testId="teams-error">{t("settings.teams.error")}</InlineAlert>
      : <LoadingLine testId="teams-loading">{t("settings.teams.loading")}</LoadingLine>;
  }
  const [teams, { profiles }] = data;
  const usable = profiles.filter((p) => !p.retired);
  const pickDialog = dialog?.kind === "new" ? dialog : null;

  return (
    <Paper variant="outlined" data-testid="teams-tab" sx={{ p: 3 }}>
      <Stack spacing={2}>
        <Stack direction="row" sx={{ alignItems: "center", gap: 2, flexWrap: "wrap" }}>
          <Typography variant="body2" sx={{ color: "text.secondary", flex: 1, minWidth: 240 }}>{t("settings.teams.intro")}</Typography>
          {staff && (
            <Button
              variant="outlined"
              startIcon={<AddRoundedIcon />}
              onClick={() => open({ kind: "new", name: "", picks: picksOf(null), makeDefault: teams.default === null })}
              data-testid="teams-new"
            >
              {t("settings.teams.new")}
            </Button>
          )}
        </Stack>
        <Typography variant="caption" sx={{ color: "text.secondary" }} data-testid="teams-station">
          {t("settings.teams.station", { station: teams.station })}
        </Typography>
        {!staff && <InlineAlert severity="info" testId="teams-read-only">{t("settings.teams.readOnly")}</InlineAlert>}
        {teams.default === null && (
          <InlineAlert severity="warning" title={t("settings.teams.noDefaultTitle")} testId="teams-no-default">
            {teams.teams.length === 0 ? t("settings.teams.noDefaultNoTeams") : t("settings.teams.noDefault")}
          </InlineAlert>
        )}
        {error !== null && dialog === null && (
          <InlineAlert severity="error" title={t("settings.teams.refused")} testId="teams-refused"><span dir="auto">{error}</span></InlineAlert>
        )}
        {teams.teams.length === 0 && (
          <Typography variant="body2" sx={{ color: "text.secondary" }} data-testid="teams-empty">{t("settings.teams.empty")}</Typography>
        )}
        {teams.teams.length > 0 && (
          // Two columns from `lg` on, so several tables fit a screen; one below, where a column would squeeze the table
          // under its seats' width. `minmax(0, 1fr)` keeps a long name from widening its column.
          <Box
            data-testid="teams-grid"
            sx={{ display: "grid", gap: 2, gridTemplateColumns: { xs: "minmax(0, 1fr)", lg: "repeat(2, minmax(0, 1fr))" }, alignItems: "start" }}
          >
            {teams.teams.map((team) => (
              <TeamCard
                // A save re-reads the list: the card starts again from what the server says.
                key={`${team.id}:${team.updated}`}
                team={team}
                teams={teams}
                usable={usable}
                staff={staff}
                onRename={() => open({ kind: "rename", team, name: team.name })}
                onDefault={(on) => void setDefault(team, on)}
                onSaved={reload}
              />
            ))}
          </Box>
        )}
        <SettingsSection title={t("settings.teams.builtinTitle")} description={t("settings.teams.builtinIntro")} testId="teams-builtin">
          <KeyValueList
            testId="teams-builtin-roles"
            rows={TEAM_ROLES.map((role) => ({ id: role, label: t(`teams.roles.${role}`), value: builtinText(teams.builtin[role]) || "—", dir: "ltr" as const }))}
          />
        </SettingsSection>
      </Stack>
      <FormDialog
        open={dialog !== null}
        onClose={() => setDialog(null)}
        onSubmit={() => void submit()}
        title={dialog?.kind === "rename" ? t("settings.teams.renameTitle", { name: dialog.team.name }) : t("settings.teams.newTitle")}
        submitLabel={dialog?.kind === "rename" ? t("settings.teams.renameSubmit") : t("settings.teams.create")}
        cancelLabel={t("register.cancel")}
        submitDisabled={dialog === null || dialog.name.trim() === ""}
        busy={busy}
        width="sm"
        testId="team-form"
      >
        <Stack sx={{ gap: 2 }}>
          {error !== null && dialog !== null && errors.name === undefined && errors.roles === undefined && (
            <InlineAlert severity="error" title={t("settings.teams.refused")} testId="team-form-refused"><span dir="auto">{error}</span></InlineAlert>
          )}
          <TextInputField
            label={t("settings.teams.fields.name")}
            value={dialog?.name ?? ""}
            onChange={(name) => setDialog((d) => (d === null ? d : { ...d, name }))}
            error={errors.name !== undefined}
            helperText={errors.name ?? t("settings.teams.help.name")}
            dir="ltr"
            testId="team-form-name"
          />
          {pickDialog !== null && (
            <>
              <RolePicks
                picks={pickDialog.picks}
                onChange={(picks) => setDialog((d) => (d?.kind === "new" ? { ...d, picks } : d))}
                teams={teams}
                usable={usable}
                disabled={busy}
                error={errors.roles}
                testId="team-form"
              />
              <CheckboxField
                label={t("settings.teams.makeDefaultOnCreate")}
                checked={pickDialog.makeDefault}
                onChange={(makeDefault) => setDialog((d) => (d?.kind === "new" ? { ...d, makeDefault } : d))}
                disabled={busy}
                testId="team-form-default"
              />
            </>
          )}
        </Stack>
      </FormDialog>
    </Paper>
  );
}

type CardProps = {
  team: Team;
  teams: Teams;
  usable: WorkerProfile[];
  staff: boolean;
  onRename: () => void;
  onDefault: (on: boolean) => void;
  onSaved: () => void;
};

/**
 * One team: its name, and its table (`SeatTable`): a seat per role with its profile's avatar, an empty seat for a role
 * left to the built-in default, the default team marked on the table. Staff choose a seat's profile from a menu that
 * hangs from the seat (click, or Enter), then save; only the roles changed are sent.
 */
function TeamCard({ team, teams, usable, staff, onRename, onDefault, onSaved }: CardProps) {
  const { t } = useTranslation();
  const snackbar = useSnackbar();
  const headingId = useId();
  const testId = `team-${team.name}`;
  const saved = picksOf(team);
  const [picks, setPicks] = useState(saved);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [menu, setMenu] = useState<{ role: TeamRole; anchor: HTMLElement } | null>(null);
  const changed = TEAM_ROLES.filter((role) => picks[role] !== saved[role]);
  useUnsavedWorkGuard(changed.length > 0);
  // A profile the team holds stays a choice even once retired; a new pick is never a retired one.
  const choices = (role: TeamRole) => {
    const held = team.roles[role];
    return [...usable, ...(held !== null && held.retired && !usable.some((p) => p.id === held.id) ? [held] : [])];
  };
  const picked = (role: TeamRole) => (picks[role] === "" ? null : choices(role).find((p) => String(p.id) === picks[role]) ?? null);
  const seats = TEAM_ROLES.map((role) => {
    const profile = picked(role);
    const roleName = t(`teams.roles.${role}`);
    const builtin = builtinText(teams.builtin[role]);
    return {
      id: role,
      role: roleName,
      occupant: profile === null ? null : { name: profile.name, ...modelMark(profile.model) },
      emptyLabel: t("settings.teams.seatEmpty"),
      label: t("settings.teams.seatPick", { role: roleName, profile: profile?.name ?? t("settings.teams.seatBuiltin", { profile: builtin }) }),
      hint: `${t(`settings.teams.roleHelp.${role}`)}${profile === null ? ` (${t("settings.teams.seatBuiltin", { profile: builtin })})` : ""}`,
    };
  });

  const save = async () => {
    setBusy(true);
    setErrors({});
    setError(null);
    try {
      const next = await updateTeam(team.id, { roles: asIds(picks, changed) });
      snackbar.show({ message: t("settings.teams.saved", { name: next.name }), severity: "success", testId: "teams-saved" });
      onSaved();
    } catch (cause) {
      setErrors(fieldErrors(cause));
      setError(refusalText(cause));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Paper component="section" variant="outlined" aria-labelledby={headingId} data-testid={testId} sx={{ p: 2 }}>
      <Stack sx={{ gap: 1.5 }}>
        <Stack direction="row" sx={{ alignItems: "center", gap: 1, flexWrap: "wrap" }}>
          <Typography id={headingId} variant="subtitle1" component="h2" dir="ltr" sx={{ fontWeight: 600 }}>{team.name}</Typography>
          <Box sx={{ flexGrow: 1 }} />
          {staff && (
            <>
              <Button size="small" onClick={onRename} aria-label={t("settings.teams.renameOne", { name: team.name })} data-testid={`${testId}-rename`}>
                {t("settings.teams.rename")}
              </Button>
              <Button
                size="small"
                onClick={() => onDefault(!team.default)}
                aria-label={t(team.default ? "settings.teams.clearDefaultOne" : "settings.teams.makeDefaultOne", { name: team.name })}
                data-testid={`${testId}-set-default`}
              >
                {t(team.default ? "settings.teams.clearDefault" : "settings.teams.makeDefault")}
              </Button>
            </>
          )}
        </Stack>
        {error !== null && errors.roles === undefined && (
          <InlineAlert severity="error" title={t("settings.teams.refused")} testId={`${testId}-refused`}><span dir="auto">{error}</span></InlineAlert>
        )}
        {errors.roles !== undefined && (
          <InlineAlert severity="error" title={t("settings.teams.refused")} testId={`${testId}-roles-refused`}><span dir="auto">{errors.roles}</span></InlineAlert>
        )}
        <SeatTable
          title={team.name}
          label={t("settings.teams.tableLabel", { name: team.name })}
          badge={team.default ? t("settings.teams.default") : undefined}
          seats={seats}
          onSeatSelect={staff ? (role, anchor) => setMenu({ role: role as TeamRole, anchor }) : undefined}
          expandedSeat={menu?.role ?? null}
          disabled={busy}
          testId={`${testId}-table`}
        />
        <AnchoredMenu
          anchorEl={menu?.anchor ?? null}
          onClose={() => setMenu(null)}
          entries={menu === null ? [] : [
            {
              id: "builtin",
              label: t("settings.teams.builtinRole", { profile: builtinText(teams.builtin[menu.role]) }),
              selected: picks[menu.role] === "",
              onClick: () => setPicks((p) => ({ ...p, [menu.role]: "" })),
            },
            ...choices(menu.role).map((p) => ({
              id: String(p.id),
              label: <span dir="ltr">{profileLabel(p)}</span>,
              selected: picks[menu.role] === String(p.id),
              onClick: () => setPicks((prev) => ({ ...prev, [menu.role]: String(p.id) })),
            })),
          ]}
          testId={`${testId}-seat-menu`}
        />
        <Typography variant="caption" sx={{ color: "text.secondary" }}>
          {staff ? `${t("settings.teams.seatHint")} ${t("settings.teams.help.roles")}` : t("settings.teams.help.roles")}
        </Typography>
        {staff && (
          <Box>
            <Button variant="contained" size="small" onClick={() => void save()} disabled={busy || changed.length === 0} aria-busy={busy || undefined} data-testid={`${testId}-save`}>
              {t("settings.teams.save")}
            </Button>
          </Box>
        )}
      </Stack>
    </Paper>
  );
}

type PicksProps = {
  picks: Picks;
  onChange: (picks: Picks) => void;
  teams: Teams;
  usable: WorkerProfile[];
  disabled: boolean;
  /** The server's refusal of the roles (`fields.roles`). */
  error: string | undefined;
  testId: string;
};

/** The four roles' pickers in the new-team dialog: a profile not retired, or the built-in default (its model and effort named). */
function RolePicks({ picks, onChange, teams, usable, disabled, error, testId }: PicksProps) {
  const { t } = useTranslation();
  return (
    <Stack sx={{ gap: 1 }}>
      {error !== undefined && (
        <InlineAlert severity="error" title={t("settings.teams.refused")} testId={`${testId}-roles-refused`}><span dir="auto">{error}</span></InlineAlert>
      )}
      <Box sx={{ display: "grid", gap: 2, gridTemplateColumns: { xs: "1fr", sm: "1fr 1fr" } }}>
        {TEAM_ROLES.map((role) => {
          const options = usable.map((p) => ({ value: String(p.id), label: profileLabel(p) }));
          return (
            <SelectField
              key={role}
              label={t(`teams.roles.${role}`)}
              value={picks[role]}
              onChange={(value) => onChange({ ...picks, [role]: value })}
              emptyOption={t("settings.teams.builtinRole", { profile: builtinText(teams.builtin[role]) })}
              options={options}
              helperText={t(`settings.teams.roleHelp.${role}`)}
              disabled={disabled}
              optionDir="ltr"
              fullWidth
              testId={`${testId}-${role}`}
            />
          );
        })}
      </Box>
      <Typography variant="caption" sx={{ color: "text.secondary" }}>{t("settings.teams.help.roles")}</Typography>
    </Stack>
  );
}
