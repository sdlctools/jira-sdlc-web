import { useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import { useTheme } from "@mui/material/styles";

import { refusalText } from "../../api/client";
import { clearToolRule, getToolRules, setToolRule, type ToolRule, type ToolRules } from "../../api/toolRules";
import { InlineAlert, StateBadge, useSnackbar } from "../../design-system/components/feedback";
import { RadioGroupField, SettingsSection, TextInputField } from "../../design-system/components/forms";
import { ExpandableRow } from "../../design-system/components/lists";
import { LoadingLine } from "../../design-system/components/states";
import SignInHint from "./SignInHint";
import { useLoad } from "./useLoad";

type Props = {
  slug: string;
  /** The issue whose own rules these are; absent, the project's. */
  issueKey?: string;
  /** Staff: rules can be set and cleared; otherwise read only, with the sign-in hint. */
  staff: boolean;
  testId: string;
};

type Answer = "allow" | "deny";

/**
 * **The tools a project's runs may use without asking** (JSW-38), beyond the fixed ones every run has: rules in Claude
 * Code's own syntax, passed to `--allowedTools` as written. At the project's level (Setup tab) or an issue's (its view),
 * which wins for its rule either way: an issue can add a rule, or deny a project's for itself. The server checks a rule
 * when it is set and says why it refuses one. Staff set and clear; the history, cleared rules kept, is folded under it.
 */
export default function ToolRulesPanel({ slug, issueKey = "", staff, testId }: Props) {
  const { t } = useTranslation();
  const loaded = useLoad(() => getToolRules(slug, issueKey), `tool-rules:${slug}:${issueKey}`);
  if (loaded.loading) return <LoadingLine testId={`${testId}-loading`}>{t("toolRules.loading")}</LoadingLine>;
  if (loaded.data === undefined) return <InlineAlert severity="error" testId={`${testId}-error`}>{t("toolRules.error")}</InlineAlert>;
  return <RulesBody slug={slug} issueKey={issueKey} staff={staff} initial={loaded.data} testId={testId} />;
}

function RulesBody({ slug, issueKey, staff, initial, testId }: Omit<Props, "issueKey"> & { issueKey: string; initial: ToolRules }) {
  const { t, i18n } = useTranslation();
  const mono = useTheme().typography.fontFamilyMonospace;
  const snackbar = useSnackbar();
  const level: ToolRule["level"] = issueKey === "" ? "project" : "issue";
  const [data, setData] = useState(initial);
  const [rule, setRule] = useState("");
  const [answer, setAnswer] = useState<Answer>("allow");
  const [busy, setBusy] = useState(false);
  const [refused, setRefused] = useState<string | null>(null);
  const [historyOpen, setHistoryOpen] = useState(false);
  const when = (v: string) => new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium", timeStyle: "short" }).format(new Date(v));
  const here = level === "project" ? data.project : data.issue;
  const code = (text: string) => <Box component="span" dir="ltr" sx={{ fontFamily: mono }}>{text}</Box>;

  const act = async (call: () => Promise<ToolRules>, done: string, doneId: string) => {
    setBusy(true);
    setRefused(null);
    try {
      setData(await call());
      setRule("");
      snackbar.show({ message: done, severity: "success", testId: doneId });
    } catch (cause) {
      setRefused(refusalText(cause));
    } finally {
      setBusy(false);
    }
  };
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (rule.trim() === "") return;
    void act(
      () => setToolRule(slug, { rule: rule.trim(), level, ...(level === "issue" ? { issue_key: issueKey } : {}), allow: answer === "allow" }),
      t("toolRules.saved"),
      `${testId}-saved`,
    );
  };

  return (
    <Box component="form" onSubmit={submit} noValidate data-testid={testId}>
      <SettingsSection title={t("toolRules.title")} description={t(`toolRules.intro.${level}`)} testId={`${testId}-section`}>
        <Stack sx={{ gap: 2 }}>
          <Typography variant="body2" data-testid={`${testId}-fixed`}>
            {t("toolRules.fixed")} {code(data.fixed.join(", "))}
          </Typography>
          <Box>
            <Typography variant="subtitle2" component="h3">{t(`toolRules.atLevel.${level}`)}</Typography>
            {here.length === 0 ? (
              <Typography variant="body2" sx={{ color: "text.secondary" }} data-testid={`${testId}-none`}>{t(`toolRules.none.${level}`)}</Typography>
            ) : (
              <Box component="ul" sx={{ m: 0, paddingInlineStart: 2.5 }} data-testid={`${testId}-list`}>
                {here.map((row) => (
                  <Box component="li" key={row.id} data-testid={`${testId}-rule-${row.id}`} sx={{ py: 0.25 }}>
                    <Stack direction="row" sx={{ gap: 1, alignItems: "center", flexWrap: "wrap" }}>
                      {code(row.rule)}
                      <StateBadge state={row.allow ? "done" : "failed"} label={t(row.allow ? "toolRules.allowed" : "toolRules.denied")} size="small" testId={`${testId}-rule-${row.id}-state`} />
                      <Typography component="span" variant="caption" sx={{ color: "text.secondary" }}>
                        {t("toolRules.setBy", { by: row.set_by, when: when(row.set_at) })}
                        {row.source_ask !== null && ` ${t("toolRules.fromCard")}`}
                        {" · "}
                        <span data-testid={`${testId}-rule-${row.id}-uses`}>
                          {row.last_used === null
                            ? t("toolRules.uses", { count: row.uses })
                            : t("toolRules.usesLast", { count: row.uses, when: when(row.last_used) })}
                        </span>
                      </Typography>
                      {row.refused !== "" && (
                        <Typography component="span" variant="caption" sx={{ color: "error.main" }} data-testid={`${testId}-rule-${row.id}-refused`}>
                          {t("toolRules.refusedRow")} <span dir="auto">{row.refused}</span>
                        </Typography>
                      )}
                      {staff && (
                        <Button
                          size="small"
                          disabled={busy}
                          onClick={() => void act(() => clearToolRule(slug, row.id), t("toolRules.cleared"), `${testId}-cleared`)}
                          aria-label={t("toolRules.clearOne", { rule: row.rule })}
                          data-testid={`${testId}-rule-${row.id}-clear`}
                        >
                          {t("toolRules.clear")}
                        </Button>
                      )}
                    </Stack>
                  </Box>
                ))}
              </Box>
            )}
          </Box>
          {level === "issue" && (
            <Typography variant="body2" data-testid={`${testId}-effective`}>
              {t("toolRules.effective")}{" "}
              {data.effective.length === 0 ? t("toolRules.effectiveNone") : code(data.effective.map((r) => r.rule).join(", "))}
            </Typography>
          )}
          {refused !== null && (
            <InlineAlert severity="error" title={t("toolRules.refused")} testId={`${testId}-refused`}>
              <span dir="auto">{refused}</span>
            </InlineAlert>
          )}
          {staff ? (
            <Box sx={{ display: "grid", gap: 2, gridTemplateColumns: { xs: "1fr", sm: "2fr 1fr" }, alignItems: "start" }}>
              <TextInputField
                label={t("toolRules.rule")}
                helperText={t("toolRules.ruleHelp")}
                value={rule}
                onChange={setRule}
                dir="ltr"
                monospace
                disabled={busy}
                testId={`${testId}-input`}
              />
              <RadioGroupField<Answer>
                label={t("toolRules.answer")}
                options={[{ value: "allow", label: t("toolRules.allow") }, { value: "deny", label: t("toolRules.deny") }]}
                value={answer}
                onChange={setAnswer}
                disabled={busy}
                testId={`${testId}-answer`}
              />
              <Box>
                <Button type="submit" variant="contained" disabled={busy || rule.trim() === ""} aria-busy={busy || undefined} data-testid={`${testId}-set`}>
                  {t("toolRules.set")}
                </Button>
              </Box>
            </Box>
          ) : (
            <SignInHint text={t("auth.hint.grants")} testId={`${testId}-sign-in-hint`} />
          )}
          <ExpandableRow
            title={t("toolRules.history")}
            preview={t("toolRules.historyCount", { count: data.history.length })}
            expanded={historyOpen}
            onChange={setHistoryOpen}
            headingLevel={3}
            testId={`${testId}-history`}
          >
            {!historyOpen ? null : data.history.length === 0 ? (
              <Typography variant="body2" sx={{ color: "text.secondary" }}>{t("toolRules.historyEmpty")}</Typography>
            ) : (
              <Box component="ol" sx={{ m: 0, paddingInlineStart: 3, typography: "body2" }} data-testid={`${testId}-history-list`}>
                {data.history.map((row) => (
                  <li key={row.id} data-testid={`${testId}-history-${row.id}`}>
                    {code(row.rule)}{" · "}
                    {[
                      t(row.allow ? "toolRules.allowed" : "toolRules.denied"),
                      row.level === "issue" ? t("toolRules.historyAt.issue", { key: row.issue_key }) : t("toolRules.historyAt.project"),
                      t("toolRules.historySet", { by: row.set_by, when: when(row.set_at) }),
                      row.cleared_at !== null ? t("toolRules.historyCleared", { by: row.cleared_by, when: when(row.cleared_at) }) : t("toolRules.historyActive"),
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
