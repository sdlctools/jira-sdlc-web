import { useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";

import { refusalText } from "../../api/client";
import { clearGrant, getGrants, MERGE_SCOPE, mergePolicyOf, setGrant, type GrantLevel, type MergePolicy } from "../../api/grants";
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

const POLICIES: MergePolicy[] = ["you", "approved-green", "approved"];

/**
 * **Who merges into the base** (JSW-44, the `merge` grant): You merge (the default), Agents when approved and checks
 * are green, or Agents when approved (a project without CI), at one level: the project's (Setup tab, beside the grants)
 * or an issue's (its view), which overrides the project's either way. An agent asks with `jsw merge`; the app checks
 * the setting and every condition, then queues the landing. Into the production branch it is always the human: not a
 * setting, so it isn't offered.
 */
export default function MergePolicyPanel({ slug, issueKey = "", staff, testId }: Props) {
  const { t } = useTranslation();
  const loaded = useLoad(() => getGrants(slug, issueKey), `grants:${slug}:${issueKey}`);
  if (loaded.loading) return <LoadingLine testId={`${testId}-loading`}>{t("mergePolicy.loading")}</LoadingLine>;
  if (loaded.data === undefined) return <InlineAlert severity="error" testId={`${testId}-error`}>{t("mergePolicy.error")}</InlineAlert>;
  return <PolicyBody slug={slug} issueKey={issueKey} staff={staff} initial={loaded.data} testId={testId} />;
}

type BodyProps = Omit<Props, "issueKey"> & { issueKey: string; initial: GrantsPayload };

function PolicyBody({ slug, issueKey, staff, initial, testId }: BodyProps) {
  const { t, i18n } = useTranslation();
  const snackbar = useSnackbar();
  const level: GrantLevel = issueKey === "" ? "project" : "issue";
  const [data, setData] = useState(initial);
  const scope = data.scopes.find((s) => s.scope === MERGE_SCOPE) ?? null;
  const here = scope?.[level] ?? null;
  const effective = scope?.effective ?? null;
  const [choice, setChoice] = useState<MergePolicy>(mergePolicyOf(here ?? (level === "issue" ? effective : null)));
  const [busy, setBusy] = useState(false);
  const [refused, setRefused] = useState<string | null>(null);
  const when = (v: string) => new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium", timeStyle: "short" }).format(new Date(v));

  const act = async (call: () => Promise<GrantsPayload & { grant: Grant }>, done: string, doneId: string) => {
    setBusy(true);
    setRefused(null);
    try {
      const next = await call();
      setData({ scopes: next.scopes, settable: next.settable, levels: next.levels, history: next.history, merge_policies: next.merge_policies, qa_modes: next.qa_modes });
      snackbar.show({ message: done, severity: "success", testId: doneId });
    } catch (cause) {
      setRefused(refusalText(cause));
    } finally {
      setBusy(false);
    }
  };

  const submit = (event: FormEvent) => {
    event.preventDefault();
    const allow = choice !== "you";
    void act(
      () => setGrant(slug, { scope: MERGE_SCOPE, level, ...(level === "issue" ? { issue_key: issueKey } : {}), allow, ...(allow ? { value: choice } : {}) }),
      t("mergePolicy.saved"),
      `${testId}-saved`,
    );
  };

  const label = (policy: MergePolicy) => t(`mergePolicy.policy.${policy}`);
  const badge = (grant: Grant | null) => {
    const policy = mergePolicyOf(grant);
    return { state: policy === "you" ? ("idle" as const) : ("done" as const), label: label(policy) };
  };
  const shown = here === null && level === "issue" ? { state: "idle" as const, label: t("mergePolicy.notSet") } : badge(here);

  return (
    <Box component="form" onSubmit={submit} noValidate data-testid={testId}>
      <SettingsSection title={t("mergePolicy.title")} description={t(`mergePolicy.intro.${level}`)} testId={`${testId}-section`}>
        <Stack sx={{ gap: 2 }}>
          <Stack sx={{ gap: 0.5 }} data-testid={`${testId}-here`}>
            <Stack direction="row" sx={{ gap: 1, alignItems: "center", flexWrap: "wrap" }}>
              <Typography variant="subtitle2" component="span">{t(`mergePolicy.atLevel.${level}`)}</Typography>
              <StateBadge state={shown.state} label={shown.label} size="small" testId={`${testId}-here-state`} />
            </Stack>
            <Typography variant="body2" sx={{ color: "text.secondary" }} data-testid={`${testId}-here-line`}>
              {here === null ? t(`mergePolicy.noneLine.${level}`) : t("mergePolicy.setBy", { by: here.set_by, when: when(here.set_at) })}
            </Typography>
          </Stack>
          {level === "issue" && (
            <Typography variant="body2" data-testid={`${testId}-effective`}>
              {t("mergePolicy.effective", { policy: label(mergePolicyOf(effective)) })}{" "}
              {effective === null ? t("mergePolicy.fromDefault") : t(`mergePolicy.from.${effective.level}`)}
            </Typography>
          )}
          <Typography variant="body2" sx={{ color: "text.secondary" }} data-testid={`${testId}-main`}>{t("mergePolicy.main")}</Typography>
          {refused !== null && (
            <InlineAlert severity="error" title={t("mergePolicy.refused")} testId={`${testId}-refused`}>
              <span dir="auto">{refused}</span>
            </InlineAlert>
          )}
          {staff ? (
            <Stack sx={{ gap: 2 }}>
              <RadioGroupField<MergePolicy>
                label={t("mergePolicy.choice")}
                options={POLICIES.map((value) => ({ value, label: t(`mergePolicy.option.${value}`) }))}
                value={choice}
                onChange={setChoice}
                disabled={busy}
                testId={`${testId}-choice`}
              />
              <Stack direction="row" sx={{ gap: 1, flexWrap: "wrap" }}>
                <Button type="submit" variant="contained" disabled={busy} aria-busy={busy || undefined} data-testid={`${testId}-set`}>
                  {t("mergePolicy.set")}
                </Button>
                <Button
                  variant="outlined"
                  disabled={busy || here === null}
                  onClick={() => here !== null && void act(() => clearGrant(slug, here.id), t("mergePolicy.cleared"), `${testId}-cleared`)}
                  data-testid={`${testId}-clear`}
                >
                  {t(`mergePolicy.clear.${level}`)}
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
