import { useState } from "react";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";

import { refusalText } from "../../api/client";
import { clearRunLimit, getRunLimits, setRunLimit, type RunLimitKind, type RunLimits } from "../../api/runLimits";
import type { RunKind } from "../../api/setup";
import { InlineAlert, useSnackbar } from "../../design-system/components/feedback";
import { SettingsSection, TextInputField } from "../../design-system/components/forms";
import { ExpandableRow } from "../../design-system/components/lists";
import { LoadingLine } from "../../design-system/components/states";
import SignInHint from "./SignInHint";
import { useLoad } from "./useLoad";

type Props = {
  slug: string;
  /** Staff: limits can be set and cleared; otherwise read only, with the sign-in hint. */
  staff: boolean;
  testId: string;
};

/**
 * **How long a project's runs may take** (JSW-114): one row per kind of run, its default beside the project's own
 * limit, in minutes. A run takes its kind's limit when it starts and keeps it (a change here moves no running run);
 * time it waits on a card doesn't count. Staff set a limit (the server checks its range and says why it refuses one)
 * or restore the default; the history, cleared rows kept, is folded under it.
 */
export default function RunLimitsPanel({ slug, staff, testId }: Props) {
  const { t } = useTranslation();
  const loaded = useLoad(() => getRunLimits(slug), `run-limits:${slug}`);
  if (loaded.loading) return <LoadingLine testId={`${testId}-loading`}>{t("runLimits.loading")}</LoadingLine>;
  if (loaded.data === undefined) return <InlineAlert severity="error" testId={`${testId}-error`}>{t("runLimits.error")}</InlineAlert>;
  return <LimitsBody slug={slug} staff={staff} initial={loaded.data} testId={testId} />;
}

function LimitsBody({ slug, staff, initial, testId }: Props & { initial: RunLimits }) {
  const { t, i18n } = useTranslation();
  const snackbar = useSnackbar();
  const [data, setData] = useState(initial);
  // What each kind's field holds while it is edited; absent, the project's limit (or empty: the default applies).
  const [drafts, setDrafts] = useState<Partial<Record<RunKind, string>>>({});
  const [busy, setBusy] = useState(false);
  const [refused, setRefused] = useState<string | null>(null);
  const [historyOpen, setHistoryOpen] = useState(false);
  const when = (v: string) => new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium", timeStyle: "short" }).format(new Date(v));
  const kindName = (kind: RunKind) => t(`runLimits.kinds.${kind}`, { defaultValue: kind });

  const act = async (kind: RunKind, call: () => Promise<RunLimits>, done: string, doneId: string) => {
    setBusy(true);
    setRefused(null);
    try {
      setData(await call());
      setDrafts((d) => {
        const next = { ...d };
        delete next[kind];
        return next;
      });
      snackbar.show({ message: done, severity: "success", testId: doneId });
    } catch (cause) {
      setRefused(refusalText(cause));
    } finally {
      setBusy(false);
    }
  };

  const valueOf = (row: RunLimitKind) => drafts[row.kind] ?? (row.minutes === null ? "" : String(row.minutes));
  const parsed = (text: string) => (/^\d+$/.test(text.trim()) ? Number(text.trim()) : null);
  const inRange = (n: number | null) => n !== null && n >= data.min && n <= data.max;

  return (
    <Box data-testid={testId}>
      <SettingsSection title={t("runLimits.title")} description={t("runLimits.intro", { min: data.min, max: data.max })} testId={`${testId}-section`}>
        <Stack sx={{ gap: 2 }}>
          <Box component="ul" sx={{ m: 0, p: 0, listStyle: "none", display: "grid", gap: 1.5 }} data-testid={`${testId}-list`}>
            {data.kinds.map((row) => {
              const text = valueOf(row);
              const minutes = parsed(text);
              const changed = text.trim() !== (row.minutes === null ? "" : String(row.minutes));
              const invalid = text.trim() !== "" && !inRange(minutes);
              const rowId = `${testId}-kind-${row.kind}`;
              return (
                <Box component="li" key={row.kind} data-testid={rowId}
                  sx={{ display: "grid", gap: 1.5, alignItems: "center", gridTemplateColumns: { xs: "1fr", sm: "minmax(9rem, 1fr) minmax(8rem, 10rem) auto" } }}>
                  <Box>
                    <Typography variant="body2" component="div" sx={{ fontWeight: 600 }}>{kindName(row.kind)}</Typography>
                    <Typography variant="caption" sx={{ color: "text.secondary" }} data-testid={`${rowId}-state`}>
                      {row.minutes === null
                        ? t("runLimits.usesDefault", { min: row.default_min })
                        : t("runLimits.overrides", { min: row.minutes, default: row.default_min, by: row.set_by, when: row.set_at === null ? "" : when(row.set_at) })}
                    </Typography>
                  </Box>
                  {staff ? (
                    <>
                      <TextInputField
                        label={t("runLimits.minutes", { kind: kindName(row.kind) })}
                        value={text}
                        onChange={(v) => setDrafts((d) => ({ ...d, [row.kind]: v }))}
                        placeholder={String(row.default_min)}
                        type="number"
                        dir="ltr"
                        error={invalid}
                        helperText={invalid ? t("runLimits.range", { min: data.min, max: data.max }) : undefined}
                        disabled={busy}
                        testId={`${rowId}-input`}
                      />
                      <Stack direction="row" sx={{ gap: 1 }}>
                        <Button
                          variant="contained"
                          size="small"
                          disabled={busy || !changed || !inRange(minutes)}
                          onClick={() => void act(row.kind, () => setRunLimit(slug, row.kind, minutes as number), t("runLimits.saved"), `${testId}-saved`)}
                          aria-label={t("runLimits.saveOne", { kind: kindName(row.kind) })}
                          data-testid={`${rowId}-save`}
                        >
                          {t("runLimits.save")}
                        </Button>
                        {row.minutes !== null && (
                          <Button
                            size="small"
                            disabled={busy}
                            onClick={() => void act(row.kind, () => clearRunLimit(slug, row.kind), t("runLimits.cleared"), `${testId}-cleared`)}
                            aria-label={t("runLimits.clearOne", { kind: kindName(row.kind) })}
                            data-testid={`${rowId}-clear`}
                          >
                            {t("runLimits.clear")}
                          </Button>
                        )}
                      </Stack>
                    </>
                  ) : (
                    <Typography variant="body2" dir="ltr" sx={{ fontVariantNumeric: "tabular-nums" }} data-testid={`${rowId}-value`}>
                      {t("runLimits.value", { min: row.effective_min })}
                    </Typography>
                  )}
                </Box>
              );
            })}
          </Box>
          {refused !== null && (
            <InlineAlert severity="error" title={t("runLimits.refused")} testId={`${testId}-refused`}>
              <span dir="auto">{refused}</span>
            </InlineAlert>
          )}
          {!staff && <SignInHint text={t("auth.hint.grants")} testId={`${testId}-sign-in-hint`} />}
          <ExpandableRow
            title={t("runLimits.history")}
            preview={t("runLimits.historyCount", { count: data.history.length })}
            expanded={historyOpen}
            onChange={setHistoryOpen}
            headingLevel={3}
            testId={`${testId}-history`}
          >
            {!historyOpen ? null : data.history.length === 0 ? (
              <Typography variant="body2" sx={{ color: "text.secondary" }}>{t("runLimits.historyEmpty")}</Typography>
            ) : (
              <Box component="ol" sx={{ m: 0, paddingInlineStart: 3, typography: "body2" }} data-testid={`${testId}-history-list`}>
                {data.history.map((row) => (
                  <li key={row.id} data-testid={`${testId}-history-${row.id}`}>
                    {[
                      kindName(row.kind),
                      t("runLimits.value", { min: row.minutes }),
                      t("runLimits.historySet", { by: row.set_by, when: when(row.set_at) }),
                      row.cleared_at !== null ? t("runLimits.historyCleared", { by: row.cleared_by, when: when(row.cleared_at) }) : t("runLimits.historyActive"),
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
