import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";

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
        : t("setup.runs.profile.cliDefault")}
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
