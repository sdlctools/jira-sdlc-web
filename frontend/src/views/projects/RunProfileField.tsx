import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Typography from "@mui/material/Typography";
import { useTheme } from "@mui/material/styles";

import { getProjectProfiles, type ProfileRole, type WorkerProfile } from "../../api/profiles";
import type { SetupRun } from "../../api/setup";
import { SelectField } from "../../design-system/components/forms";
import { useLoad } from "../shared/useLoad";
import { profileLabel } from "./profileLabel";

type FieldProps = {
  slug: string;
  /** The run's role, whose project default applies when none is picked; null for a run without one (survey, stack). */
  role: ProfileRole | null;
  value: number | null;
  onChange: (profile: number | null) => void;
  testId: string;
};

/**
 * **The worker profile for one run** (JSW-20), in a run's start dialog: the project's default for the run's role (or
 * the CLI's default model, without one), or another of the profiles not retired. Read when the dialog opens.
 */
export default function RunProfileField({ slug, role, value, onChange, testId }: FieldProps) {
  const { t } = useTranslation();
  const loaded = useLoad(() => getProjectProfiles(slug), `profiles:${slug}`);
  const fallback = role === null ? null : (loaded.data?.defaults[role] ?? null);
  const usable = (loaded.data?.profiles ?? []).filter((p) => !p.retired);
  return (
    <SelectField
      label={t("setup.runs.profile.label")}
      value={value === null ? "" : String(value)}
      onChange={(next) => onChange(next === "" ? null : Number(next))}
      emptyOption={fallback !== null && !fallback.retired
        ? t("setup.runs.profile.projectDefault", { profile: profileLabel(fallback) })
        : role === "qa" ? t("setup.runs.profile.qaDefault") : t("setup.runs.profile.cliDefault")}
      options={usable.map((p) => ({ value: String(p.id), label: profileLabel(p) }))}
      helperText={loaded.error !== undefined ? t("setup.runs.profile.loadError") : t("setup.runs.profile.help")}
      optionDir="ltr"
      fullWidth
      testId={testId}
    />
  );
}

/** What a run ran with, in its meta line: its profile and model, or "default model" (a run from before profiles). */
export function RunProfileText({ run, testId }: { run: SetupRun; testId: string }) {
  const { t } = useTranslation();
  if (run.model === "") return <span data-testid={testId}>{t("setup.runs.profile.none")}</span>;
  return (
    <Box component="span" dir="ltr" data-testid={testId}>
      {profileLabel({ name: run.profile?.name ?? "", model: run.model, effort: run.effort as WorkerProfile["effort"] })}
    </Box>
  );
}

/** A run's cost as the stream's result reported it: what the tokens would cost at API prices. */
export function RunCostText({ cost }: { cost: number }) {
  const { t, i18n } = useTranslation();
  return <>{t("setup.runs.cost", { cost: new Intl.NumberFormat(i18n.language, { style: "currency", currency: "USD" }).format(cost) })}</>;
}

/**
 * A run's cost in its meta line (JSW-38): a new run's as reported; a revision's own share (its reported total less the
 * run it resumed, which Claude Code reports as the session's running total), with that total beside it. Unknown stays
 * unknown: a revision whose own share can't be read says so, never shows the total as its own.
 */
export function RunCostLine({ run, testId }: { run: SetupRun; testId: string }) {
  const { t, i18n } = useTranslation();
  const usd = (v: number) => new Intl.NumberFormat(i18n.language, { style: "currency", currency: "USD" }).format(v);
  if (run.cost_usd === null) return null;
  if (run.revises === null) return <span data-testid={testId}> · <RunCostText cost={run.cost_usd} /></span>;
  const own = run.own_cost_usd ?? null;
  return (
    <span data-testid={testId}>
      {" · "}
      {own === null ? t("setup.runs.ownCostUnknown") : t("setup.runs.ownCost", { cost: usd(own) })}
      {" · "}
      {t("setup.runs.sessionCost", { cost: usd(run.session_cost_usd ?? run.cost_usd) })}
    </span>
  );
}

/** What a run may use without asking (JSW-38): the fixed tools, then the rules it was queued with and where each came from. */
export function RunAllowedTools({ run, testId }: { run: SetupRun; testId: string }) {
  const { t } = useTranslation();
  const mono = useTheme().typography.fontFamilyMonospace;
  const tools = run.allowed_tools ?? [];
  if (tools.length === 0) return null;
  const extra = tools.filter((e) => e.source !== "fixed");
  return (
    <Typography variant="caption" sx={{ color: "text.secondary" }} data-testid={testId}>
      {t("setup.runs.allowed.fixed", { tools: tools.filter((e) => e.source === "fixed").map((e) => e.rule).join(", ") })}
      {extra.length === 0
        ? ` ${t("setup.runs.allowed.noRules")}`
        : extra.map((e) => (
          <Box component="span" key={`${e.source}-${e.rule}`} data-testid={`${testId}-${e.source}`}>
            {" · "}
            <Box component="span" dir="ltr" sx={{ fontFamily: mono }}>{e.rule}</Box>{" "}
            {t(`setup.runs.allowed.from.${e.source}`)}
          </Box>
        ))}
    </Typography>
  );
}
