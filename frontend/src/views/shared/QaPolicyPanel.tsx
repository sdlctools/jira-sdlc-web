import { useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";

import { refusalText } from "../../api/client";
import { clearGrant, getGrants, QA_SCOPE, qaModeOf, setGrant, type GrantLevel, type QaMode } from "../../api/grants";
import type { Grant, GrantsPayload } from "../../api/types";
import { InlineAlert, StateBadge, useSnackbar } from "../../design-system/components/feedback";
import { RadioGroupField, SettingsSection } from "../../design-system/components/forms";
import { LoadingLine } from "../../design-system/components/states";
import SignInHint from "./SignInHint";
import { useLoad } from "./useLoad";

type Props = {
  slug: string;
  /** The issue whose own setting this is; absent, the project's. */
  issueKey?: string;
  /** Staff: the choice and Clear are offered; otherwise read only, with the sign-in hint. */
  staff: boolean;
  testId: string;
};

const MODES: QaMode[] = ["off", "reported", "required"];

/**
 * **QA: whether the executor's end runs QA, and whether the reviewer waits for it** (JSW-51, the `qa` grant): QA off
 * (the default), QA on (reported, not required), or QA required (a reviewer run, and an agent's merge, wait until the
 * latest QA on the worktree's heads passed, or wasn't needed), at one level: the project's (Setup tab, beside the merge
 * setting) or an issue's (its view), which overrides the project's either way. The human's Merge isn't held.
 */
export default function QaPolicyPanel({ slug, issueKey = "", staff, testId }: Props) {
  const { t } = useTranslation();
  const loaded = useLoad(() => getGrants(slug, issueKey), `grants:${slug}:${issueKey}`);
  if (loaded.loading) return <LoadingLine testId={`${testId}-loading`}>{t("qa.policy.loading")}</LoadingLine>;
  if (loaded.data === undefined) return <InlineAlert severity="error" testId={`${testId}-error`}>{t("qa.policy.error")}</InlineAlert>;
  return <PolicyBody slug={slug} issueKey={issueKey} staff={staff} initial={loaded.data} testId={testId} />;
}

type BodyProps = Omit<Props, "issueKey"> & { issueKey: string; initial: GrantsPayload };

const BADGE: Record<QaMode, "idle" | "done" | "waiting"> = { off: "idle", reported: "done", required: "waiting" };

function PolicyBody({ slug, issueKey, staff, initial, testId }: BodyProps) {
  const { t, i18n } = useTranslation();
  const snackbar = useSnackbar();
  const level: GrantLevel = issueKey === "" ? "project" : "issue";
  const [data, setData] = useState(initial);
  const scope = data.scopes.find((s) => s.scope === QA_SCOPE) ?? null;
  const here = scope?.[level] ?? null;
  const effective = scope?.effective ?? null;
  const [choice, setChoice] = useState<QaMode>(qaModeOf(here ?? (level === "issue" ? effective : null)));
  const [busy, setBusy] = useState(false);
  const [refused, setRefused] = useState<string | null>(null);
  const when = (v: string) => new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium", timeStyle: "short" }).format(new Date(v));

  const act = async (call: () => Promise<GrantsPayload & { grant: Grant }>, done: string, doneId: string) => {
    setBusy(true);
    setRefused(null);
    try {
      const next = await call();
      setData({
        scopes: next.scopes, settable: next.settable, levels: next.levels, history: next.history,
        merge_policies: next.merge_policies, qa_modes: next.qa_modes,
      });
      snackbar.show({ message: done, severity: "success", testId: doneId });
    } catch (cause) {
      setRefused(refusalText(cause));
    } finally {
      setBusy(false);
    }
  };

  const submit = (event: FormEvent) => {
    event.preventDefault();
    const allow = choice !== "off";
    void act(
      () => setGrant(slug, { scope: QA_SCOPE, level, ...(level === "issue" ? { issue_key: issueKey } : {}), allow, ...(allow ? { value: choice } : {}) }),
      t("qa.policy.saved"),
      `${testId}-saved`,
    );
  };

  const label = (mode: QaMode) => t(`qa.policy.mode.${mode}`);
  const shown = here === null && level === "issue"
    ? { state: "idle" as const, label: t("qa.policy.notSet") }
    : { state: BADGE[qaModeOf(here)], label: label(qaModeOf(here)) };

  return (
    <Box component="form" onSubmit={submit} noValidate data-testid={testId}>
      <SettingsSection title={t("qa.policy.title")} description={t(`qa.policy.intro.${level}`)} testId={`${testId}-section`}>
        <Stack sx={{ gap: 2 }}>
          <Stack sx={{ gap: 0.5 }} data-testid={`${testId}-here`}>
            <Stack direction="row" sx={{ gap: 1, alignItems: "center", flexWrap: "wrap" }}>
              <Typography variant="subtitle2" component="span">{t(`qa.policy.atLevel.${level}`)}</Typography>
              <StateBadge state={shown.state} label={shown.label} size="small" testId={`${testId}-here-state`} />
            </Stack>
            <Typography variant="body2" sx={{ color: "text.secondary" }} data-testid={`${testId}-here-line`}>
              {here === null ? t(`qa.policy.noneLine.${level}`) : t("qa.policy.setBy", { by: here.set_by, when: when(here.set_at) })}
            </Typography>
          </Stack>
          {level === "issue" && (
            <Typography variant="body2" data-testid={`${testId}-effective`}>
              {t("qa.policy.effective", { mode: label(qaModeOf(effective)) })}{" "}
              {effective === null ? t("qa.policy.fromDefault") : t(`qa.policy.from.${effective.level}`)}
            </Typography>
          )}
          <Typography variant="body2" sx={{ color: "text.secondary" }} data-testid={`${testId}-human`}>{t("qa.policy.human")}</Typography>
          {refused !== null && (
            <InlineAlert severity="error" title={t("qa.policy.refused")} testId={`${testId}-refused`}>
              <span dir="auto">{refused}</span>
            </InlineAlert>
          )}
          {staff ? (
            <Stack sx={{ gap: 2 }}>
              <RadioGroupField<QaMode>
                label={t("qa.policy.choice")}
                options={MODES.map((value) => ({ value, label: t(`qa.policy.option.${value}`) }))}
                value={choice}
                onChange={setChoice}
                disabled={busy}
                testId={`${testId}-choice`}
              />
              <Stack direction="row" sx={{ gap: 1, flexWrap: "wrap" }}>
                <Button type="submit" variant="contained" disabled={busy} aria-busy={busy || undefined} data-testid={`${testId}-set`}>
                  {t("qa.policy.set")}
                </Button>
                <Button
                  variant="outlined"
                  disabled={busy || here === null}
                  onClick={() => here !== null && void act(() => clearGrant(slug, here.id), t("qa.policy.cleared"), `${testId}-cleared`)}
                  data-testid={`${testId}-clear`}
                >
                  {t(`qa.policy.clear.${level}`)}
                </Button>
              </Stack>
            </Stack>
          ) : (
            <SignInHint text={t("auth.hint.grants")} testId={`${testId}-sign-in-hint`} />
          )}
        </Stack>
      </SettingsSection>
    </Box>
  );
}
