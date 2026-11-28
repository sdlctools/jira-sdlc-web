import { useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";

import { refusalText } from "../../api/client";
import { clearGrant, getGrants, RESOLVE_SCOPE, setGrant, type GrantLevel } from "../../api/grants";
import type { Grant, GrantsPayload } from "../../api/types";
import { InlineAlert, StateBadge, useSnackbar } from "../../design-system/components/feedback";
import { RadioGroupField, SettingsSection, TextInputField } from "../../design-system/components/forms";
import { ExpandableRow } from "../../design-system/components/lists";
import { LoadingLine } from "../../design-system/components/states";
import SignInHint from "./SignInHint";
import { useLoad } from "./useLoad";

type Props = {
  slug: string;
  /** The issue whose own grant this is; absent, the project's. */
  issueKey?: string;
  /** Staff: Allow / Deny and Clear are offered; otherwise read only, with the sign-in hint. */
  staff: boolean;
  /** A grant was set or cleared: what the screen shows from it (the merge card's grant) may have changed. */
  onChanged?: () => void;
  testId: string;
};

type Answer = "allow" | "deny";

/**
 * **The standing answer to the merge-conflict question** (JSW-33, scope `resolve-conflicts`), at one level: the
 * project's (Setup tab), or an issue's (its view), which overrides the project's either way. Shows the grant in force
 * there (allowed, denied or none), who set it and when, its expiry; on an issue, also what is in force for it and from
 * which level. Staff set Allow or Deny, with an optional expiry, which replaces the grant in force there, or Clear it.
 * The history, cleared and expired grants kept, is folded under it.
 */
export default function ResolveGrantPanel({ slug, issueKey = "", staff, onChanged, testId }: Props) {
  const { t } = useTranslation();
  const loaded = useLoad(() => getGrants(slug, issueKey), `grants:${slug}:${issueKey}`);
  if (loaded.loading) return <LoadingLine testId={`${testId}-loading`}>{t("grants.loading")}</LoadingLine>;
  if (loaded.data === undefined) return <InlineAlert severity="error" testId={`${testId}-error`}>{t("grants.error")}</InlineAlert>;
  return <GrantBody slug={slug} issueKey={issueKey} staff={staff} initial={loaded.data} onChanged={onChanged} testId={testId} />;
}

type BodyProps = Omit<Props, "issueKey"> & { issueKey: string; initial: GrantsPayload };

function GrantBody({ slug, issueKey, staff, initial, onChanged, testId }: BodyProps) {
  const { t, i18n } = useTranslation();
  const snackbar = useSnackbar();
  const level: GrantLevel = issueKey === "" ? "project" : "issue";
  const [data, setData] = useState(initial);
  const scope = data.scopes.find((s) => s.scope === RESOLVE_SCOPE) ?? null;
  const here = scope?.[level] ?? null;
  const [answer, setAnswer] = useState<Answer>(here?.allow === false ? "deny" : "allow");
  const [expires, setExpires] = useState("");
  const [busy, setBusy] = useState(false);
  const [refused, setRefused] = useState<string | null>(null);
  const [historyOpen, setHistoryOpen] = useState(false);
  const when = (v: string) => new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium", timeStyle: "short" }).format(new Date(v));

  const act = async (call: () => Promise<GrantsPayload & { grant: Grant }>, done: string, doneId: string) => {
    setBusy(true);
    setRefused(null);
    try {
      const next = await call();
      setData({ scopes: next.scopes, settable: next.settable, levels: next.levels, history: next.history });
      setExpires("");
      snackbar.show({ message: done, severity: "success", testId: doneId });
      onChanged?.();
    } catch (cause) {
      setRefused(refusalText(cause));
    } finally {
      setBusy(false);
    }
  };

  const submit = (event: FormEvent) => {
    event.preventDefault();
    // The field holds the reader's local time; the server takes an ISO instant (and refuses one it can't read).
    const at = expires === "" ? null : new Date(expires);
    const expiresAt = at === null ? undefined : Number.isNaN(at.getTime()) ? expires : at.toISOString();
    void act(
      () => setGrant(slug, { scope: RESOLVE_SCOPE, level, ...(level === "issue" ? { issue_key: issueKey } : {}), allow: answer === "allow", ...(expiresAt !== undefined ? { expires_at: expiresAt } : {}) }),
      t("grants.saved"),
      `${testId}-saved`,
    );
  };

  const stateOf = (grant: Grant | null) =>
    grant === null ? (
      { state: "idle" as const, label: t("grants.none") }
    ) : grant.allow ? (
      { state: "done" as const, label: t("grants.allowed") }
    ) : (
      { state: "failed" as const, label: t("grants.denied") }
    );
  const shown = stateOf(here);
  const effective = scope?.effective ?? null;

  return (
    <Box component="form" onSubmit={submit} noValidate data-testid={testId}>
      <SettingsSection title={t("grants.title")} description={t(`grants.intro.${level}`)} testId={`${testId}-section`}>
        <Stack sx={{ gap: 2 }}>
          <Stack sx={{ gap: 0.5 }} data-testid={`${testId}-here`}>
            <Stack direction="row" sx={{ gap: 1, alignItems: "center", flexWrap: "wrap" }}>
              <Typography variant="subtitle2" component="span">{t(`grants.atLevel.${level}`)}</Typography>
              <StateBadge state={shown.state} label={shown.label} size="small" testId={`${testId}-here-state`} />
            </Stack>
            <Typography variant="body2" sx={{ color: "text.secondary" }} data-testid={`${testId}-here-line`}>
              {here === null
                ? t(`grants.noneLine.${level}`)
                : `${t("grants.setBy", { by: here.set_by, when: when(here.set_at) })} ${here.expires_at !== null ? t("grants.expires", { when: when(here.expires_at) }) : t("grants.noExpiry")}`}
            </Typography>
          </Stack>
          {level === "issue" && (
            <Typography variant="body2" data-testid={`${testId}-effective`}>
              {t("grants.effective")}{" "}
              {effective === null
                ? t("grants.effectiveNone")
                : t("grants.effectiveLine", { state: stateOf(effective).label, from: t(`grants.from.${effective.level}`) })}
            </Typography>
          )}
          {refused !== null && (
            <InlineAlert severity="error" title={t("grants.refused")} testId={`${testId}-refused`}>
              <span dir="auto">{refused}</span>
            </InlineAlert>
          )}
          {staff ? (
            <Stack sx={{ gap: 2 }}>
              <Box sx={{ display: "grid", gap: 2, gridTemplateColumns: { xs: "1fr", sm: "1fr 1fr" }, alignItems: "start" }}>
                <RadioGroupField<Answer>
                  label={t("grants.answer")}
                  options={[{ value: "allow", label: t("grants.allow") }, { value: "deny", label: t("grants.deny") }]}
                  value={answer}
                  onChange={setAnswer}
                  disabled={busy}
                  testId={`${testId}-answer`}
                />
                <TextInputField
                  label={t("grants.expiresAt")}
                  value={expires}
                  onChange={setExpires}
                  type="datetime-local"
                  helperText={t("grants.expiresHelp")}
                  dir="ltr"
                  disabled={busy}
                  testId={`${testId}-expires`}
                />
              </Box>
              <Stack direction="row" sx={{ gap: 1, flexWrap: "wrap" }}>
                <Button type="submit" variant="contained" disabled={busy} aria-busy={busy || undefined} data-testid={`${testId}-set`}>
                  {t("grants.set")}
                </Button>
                <Button
                  variant="outlined"
                  disabled={busy || here === null}
                  onClick={() => here !== null && void act(() => clearGrant(slug, here.id), t("grants.cleared"), `${testId}-cleared`)}
                  data-testid={`${testId}-clear`}
                >
                  {t("grants.clear")}
                </Button>
              </Stack>
            </Stack>
          ) : (
            <SignInHint text={t("auth.hint.grants")} testId={`${testId}-sign-in-hint`} />
          )}
          <ExpandableRow
            title={t("grants.history")}
            preview={t("grants.historyCount", { count: data.history.length })}
            expanded={historyOpen}
            onChange={setHistoryOpen}
            headingLevel={3}
            testId={`${testId}-history`}
          >
            {!historyOpen ? null : data.history.length === 0 ? (
              <Typography variant="body2" sx={{ color: "text.secondary" }}>{t("grants.historyEmpty")}</Typography>
            ) : (
              <Box component="ol" sx={{ m: 0, paddingInlineStart: 3, typography: "body2" }} data-testid={`${testId}-history-list`}>
                {data.history.map((grant) => (
                  <li key={grant.id} data-testid={`${testId}-history-${grant.id}`}>
                    {[
                      stateOf(grant).label,
                      grant.level === "issue" ? t("grants.historyAt.issue", { key: grant.issue_key }) : t("grants.historyAt.project"),
                      t("grants.historySet", { by: grant.set_by, when: when(grant.set_at) }),
                      grant.state === "cleared" && grant.cleared_at !== null
                        ? t("grants.historyState.cleared", { by: grant.cleared_by, when: when(grant.cleared_at) })
                        : grant.state === "expired" && grant.expires_at !== null
                          ? t("grants.historyState.expired", { when: when(grant.expires_at) })
                          : t("grants.historyState.active"),
                    ].join(" · ")}
                  </li>
                ))}
              </Box>
            )}
          </ExpandableRow>
        </Stack>
      </SettingsSection>
    </Box>
  );
}
