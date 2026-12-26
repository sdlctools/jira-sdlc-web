import { useState } from "react";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";

import { refusalText } from "../../api/client";
import { clearRunLimit, getRunLimits, setRunLimit, type LimitKind, type LimitRange, type RunLimitKind, type RunLimits } from "../../api/runLimits";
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

/** The tokens are typed in thousands: 900, never 900000. */
const THOUSAND = 1000;

/**
 * **A project's run limits**: one row per kind of run, with after how many minutes it gets its one notice (empty: none;
 * time never stops a run) and how many thousand tokens its conversation may hold before it stops and reports. A change
 * counts at once, for the runs under way too. Staff set both (the server checks their ranges and says why it refuses one)
 * or restore the kind's defaults; the history, cleared rows kept, is folded under it.
 */
export default function RunLimitsPanel({ slug, staff, testId }: Props) {
  const { t } = useTranslation();
  const loaded = useLoad(() => getRunLimits(slug), `run-limits:${slug}`);
  if (loaded.loading) return <LoadingLine testId={`${testId}-loading`}>{t("runLimits.loading")}</LoadingLine>;
  if (loaded.data === undefined) return <InlineAlert severity="error" testId={`${testId}-error`}>{t("runLimits.error")}</InlineAlert>;
  return <LimitsBody slug={slug} staff={staff} initial={loaded.data} testId={testId} />;
}

/** What a kind's two fields hold, as typed. */
type Draft = { minutes: string; tokens: string };
const draftOf = (row: RunLimitKind): Draft => ({
  minutes: row.time.value === null ? "" : String(row.time.value),
  tokens: row.context === null ? "" : String(row.context.value / THOUSAND),
});
const whole = (text: string) => (/^\d+$/.test(text.trim()) ? Number(text.trim()) : null);
const within = (n: number | null, { min, max }: LimitRange) => n !== null && n >= min && n <= max;

function LimitsBody({ slug, staff, initial, testId }: Props & { initial: RunLimits }) {
  const { t, i18n } = useTranslation();
  const snackbar = useSnackbar();
  const [data, setData] = useState(initial);
  // What each kind's fields hold while they are edited; absent, what is in force.
  const [drafts, setDrafts] = useState<Partial<Record<LimitKind, Draft>>>({});
  const [busy, setBusy] = useState(false);
  const [refused, setRefused] = useState<string | null>(null);
  const [historyOpen, setHistoryOpen] = useState(false);
  const when = (v: string) => new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium", timeStyle: "short" }).format(new Date(v));
  const grouped = (n: number) => new Intl.NumberFormat(i18n.language).format(n);
  const kindName = (kind: LimitKind) => t(`runLimits.kinds.${kind}`, { defaultValue: kind });
  const minutesText = (n: number | null) => (n === null ? t("runLimits.noNotice") : t("runLimits.minutesValue", { min: n }));
  const tokensText = (n: number) => t("runLimits.tokensValue", { n: grouped(n) });
  const thousands: LimitRange = { min: data.tokens.min / THOUSAND, max: data.tokens.max / THOUSAND };

  /** Each call in turn; the first refusal stops them, with what was already saved shown. */
  const act = async (kind: LimitKind, calls: (() => Promise<RunLimits>)[], done: string, doneId: string) => {
    setBusy(true);
    setRefused(null);
    try {
      for (const call of calls) setData(await call());
      setDrafts((d) => ({ ...d, [kind]: undefined }));
      snackbar.show({ message: done, severity: "success", testId: doneId });
    } catch (cause) {
      setRefused(refusalText(cause));
    } finally {
      setBusy(false);
    }
  };

  /** Who set what of a kind, and the default it replaced; "" when both are the defaults. */
  const setBy = (row: RunLimitKind) => [
    ...(row.time.set ? [t("runLimits.timeSet", { default: row.time.default, by: row.time.set_by, when: row.time.set_at === null ? "" : when(row.time.set_at) })] : []),
    ...(row.context?.set ? [t("runLimits.contextSet", { default: grouped(row.context.default), by: row.context.set_by, when: row.context.set_at === null ? "" : when(row.context.set_at) })] : []),
  ].join(" ");

  return (
    <Box data-testid={testId}>
      <SettingsSection title={t("runLimits.title")} description={t("runLimits.intro")} testId={`${testId}-section`}>
        <Stack sx={{ gap: 2 }}>
          <Box component="ul" sx={{ m: 0, p: 0, listStyle: "none", display: "grid", gap: 1.5 }} data-testid={`${testId}-list`}>
            {data.kinds.map((row) => {
              const now = draftOf(row);
              const draft = drafts[row.kind] ?? now;
              const minutes = whole(draft.minutes);
              const tokens = whole(draft.tokens);
              const badMinutes = draft.minutes.trim() !== "" && !within(minutes, data.minutes);
              const badTokens = row.context !== null && !within(tokens, thousands);
              const newMinutes = draft.minutes.trim() !== now.minutes;
              const newTokens = row.context !== null && draft.tokens.trim() !== now.tokens;
              const edit = (part: Partial<Draft>) => setDrafts((d) => ({ ...d, [row.kind]: { ...draft, ...part } }));
              const rowId = `${testId}-kind-${row.kind}`;
              const name = kindName(row.kind);
              return (
                <Box component="li" key={row.kind} data-testid={rowId}
                  sx={{ display: "grid", gap: 1.5, alignItems: "start", gridTemplateColumns: { xs: "1fr", md: "minmax(11rem, 1fr) 14rem 14rem minmax(15rem, auto)" } }}>
                  <Box sx={{ alignSelf: "center" }}>
                    <Typography variant="body2" component="div" sx={{ fontWeight: 600 }}>{name}</Typography>
                    <Typography variant="caption" component="div" dir="auto" sx={{ color: "text.secondary" }} data-testid={`${rowId}-state`}>
                      {setBy(row) || t("runLimits.defaults")}
                    </Typography>
                  </Box>
                  {staff ? (
                    <>
                      <TextInputField
                        label={t("runLimits.minutes", { kind: name })}
                        value={draft.minutes}
                        onChange={(v) => edit({ minutes: v })}
                        placeholder={t("runLimits.noNotice")}
                        type="number"
                        dir="ltr"
                        error={badMinutes}
                        helperText={badMinutes ? t("runLimits.minutesRange", data.minutes) : undefined}
                        disabled={busy}
                        testId={`${rowId}-minutes`}
                      />
                      {row.context === null ? (
                        <Typography variant="body2" sx={{ color: "text.secondary", alignSelf: "center" }} data-testid={`${rowId}-no-context`}>{t("runLimits.noContext")}</Typography>
                      ) : (
                        <TextInputField
                          label={t("runLimits.tokens", { kind: name })}
                          value={draft.tokens}
                          onChange={(v) => edit({ tokens: v })}
                          type="number"
                          dir="ltr"
                          error={badTokens}
                          helperText={badTokens ? t("runLimits.tokensRange", { min: grouped(thousands.min), max: grouped(thousands.max) }) : undefined}
                          disabled={busy}
                          testId={`${rowId}-tokens`}
                        />
                      )}
                      <Stack direction="row" sx={{ gap: 1, alignSelf: "center" }}>
                        <Button
                          variant="contained"
                          size="small"
                          disabled={busy || !(newMinutes || newTokens) || badMinutes || badTokens}
                          onClick={() => void act(row.kind, [
                            ...(newMinutes ? [() => setRunLimit(slug, row.kind, { minutes })] : []),
                            ...(newTokens ? [() => setRunLimit(slug, row.kind, { tokens: (tokens as number) * THOUSAND })] : []),
                          ], t("runLimits.saved"), `${testId}-saved`)}
                          aria-label={t("runLimits.saveOne", { kind: name })}
                          data-testid={`${rowId}-save`}
                        >
                          {t("runLimits.save")}
                        </Button>
                        {(row.time.set || row.context?.set === true) && (
                          <Button
                            size="small"
                            disabled={busy}
                            onClick={() => void act(row.kind, [
                              ...(row.time.set ? [() => clearRunLimit(slug, row.kind, "time")] : []),
                              ...(row.context?.set === true ? [() => clearRunLimit(slug, row.kind, "context")] : []),
                            ], t("runLimits.cleared"), `${testId}-cleared`)}
                            aria-label={t("runLimits.clearOne", { kind: name })}
                            data-testid={`${rowId}-clear`}
                          >
                            {t("runLimits.clear")}
                          </Button>
                        )}
                      </Stack>
                    </>
                  ) : (
                    <>
                      <Typography variant="body2" data-testid={`${rowId}-minutes-value`}>{minutesText(row.time.value)}</Typography>
                      <Typography variant="body2" data-testid={`${rowId}-tokens-value`}>{row.context === null ? t("runLimits.noContext") : tokensText(row.context.value)}</Typography>
                    </>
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
                      row.what === "context" ? tokensText(row.tokens ?? 0) : minutesText(row.minutes),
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
