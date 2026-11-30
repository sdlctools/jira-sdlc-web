import { useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import AddRoundedIcon from "@mui/icons-material/AddRounded";
import DeleteOutlineRoundedIcon from "@mui/icons-material/DeleteOutlineRounded";

import { refusalText } from "../../api/client";
import { getPrices, PRICE_FIELDS, savePrices, type ModelPrice, type PriceField, type Prices } from "../../api/prices";
import { IconAction } from "../../design-system/components/toolbars";
import { InlineAlert, useSnackbar } from "../../design-system/components/feedback";
import { TextInputField } from "../../design-system/components/forms";
import { LoadingLine } from "../../design-system/components/states";
import { useIsStaff } from "../auth/AuthProvider";
import { useLoad } from "../shared/useLoad";

/** A row as the form holds it: every number as typed; `window` "" = unknown (JSW-58). */
type Row = { key: number; model: string; window: string } & Record<PriceField, string>;

const toRow = (m: ModelPrice, key: number): Row => ({
  key, model: m.model, window: m.context_window == null ? "" : String(m.context_window),
  ...(Object.fromEntries(PRICE_FIELDS.map((f) => [f, String(m[f])])) as Record<PriceField, string>),
});

/**
 * **Settings → Prices** (`/settings/prices`, JSW-38): each model's API prices per million tokens, which price what a
 * run's tokens cost and what a follow-up would (resume or fresh), all labelled API-equivalent; a model without a row
 * has no estimate. K, the dollars per 1% of a subscription's 5-hour window: set, each estimate also reads as a share of
 * the window. And the follow-up badge's two session sizes (a short fix's, the default's too, and a long fix's). JSW-58:
 * each model's context window (empty: unknown), and the two context warnings' thresholds a live run's meter and its
 * `run.context_high` read. Staff save the whole table; anyone reads it.
 */
export default function PricesTab() {
  const { t } = useTranslation();
  const loaded = useLoad(() => getPrices(), "prices");
  if (loaded.loading) return <LoadingLine testId="prices-loading">{t("settings.prices.loading")}</LoadingLine>;
  if (loaded.data === undefined) return <InlineAlert severity="error" testId="prices-error">{t("settings.prices.error")}</InlineAlert>;
  return <PricesForm initial={loaded.data} />;
}

function PricesForm({ initial }: { initial: Prices }) {
  const { t, i18n } = useTranslation();
  const staff = useIsStaff();
  const snackbar = useSnackbar();
  const [rows, setRows] = useState<Row[]>(() => initial.models.map(toRow));
  const [nextKey, setNextKey] = useState(initial.models.length);
  const [k, setK] = useState(initial.window_k_usd === null ? "" : String(initial.window_k_usd));
  // The follow-up badge's session sizes (§7), beside K: today's sessions reach 340–480K, so 200K may say Fresh always.
  const [short, setShort] = useState(String(initial.resume_short_max_tokens));
  const [long, setLong] = useState(String(initial.resume_long_max_tokens));
  const [warn, setWarn] = useState(String(initial.context_warn_pct));
  const [high, setHigh] = useState(String(initial.context_high_pct));
  const grouped = (n: number) => new Intl.NumberFormat(i18n.language).format(n);
  const [busy, setBusy] = useState(false);
  const [refused, setRefused] = useState<string | null>(null);
  const set = (key: number, field: keyof Row, value: string) => setRows((all) => all.map((r) => (r.key === key ? { ...r, [field]: value } : r)));

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setRefused(null);
    try {
      // The server checks every number; a field it can't read is sent as typed, so its refusal names it.
      const num = (v: string) => (v.trim() !== "" && !Number.isNaN(Number(v)) ? Number(v) : v) as number;
      const saved = await savePrices(
        rows.map((r) => ({
          model: r.model.trim(), context_window: r.window.trim() === "" ? null : num(r.window),
          ...(Object.fromEntries(PRICE_FIELDS.map((f) => [f, num(r[f])])) as Record<PriceField, number>),
        })),
        {
          window_k_usd: k.trim() === "" ? null : num(k), resume_short_max_tokens: num(short), resume_long_max_tokens: num(long),
          context_warn_pct: num(warn), context_high_pct: num(high),
        },
      );
      setRows(saved.models.map(toRow));
      setShort(String(saved.resume_short_max_tokens));
      setLong(String(saved.resume_long_max_tokens));
      setWarn(String(saved.context_warn_pct));
      setHigh(String(saved.context_high_pct));
      setNextKey(saved.models.length);
      snackbar.show({ message: t("settings.prices.saved"), severity: "success", testId: "prices-saved" });
    } catch (cause) {
      setRefused(refusalText(cause));
    } finally {
      setBusy(false);
    }
  };

  const off = !staff || busy;
  return (
    <Box component="form" onSubmit={(e) => void submit(e)} noValidate data-testid="prices">
      <Stack sx={{ gap: 2, maxWidth: 1100 }}>
        <Typography variant="body2" sx={{ color: "text.secondary" }}>{t("settings.prices.intro")}</Typography>
        {!staff && <InlineAlert severity="info" testId="prices-read-only">{t("settings.prices.readOnly")}</InlineAlert>}
        <Stack sx={{ gap: 1.5 }}>
          {rows.length === 0 && <Typography variant="body2" sx={{ color: "text.secondary" }}>{t("settings.prices.empty")}</Typography>}
          {rows.map((row) => (
            <Paper key={row.key} variant="outlined" sx={{ p: 1.5 }} role="group" aria-label={row.model || t("settings.prices.newModel")} data-testid={`prices-row-${row.key}`}>
              <Box sx={{ display: "grid", gap: 1, gridTemplateColumns: { xs: "1fr 1fr", md: "2fr repeat(6, 1fr) auto" }, alignItems: "start" }}>
                <TextInputField label={t("settings.prices.fields.model")} value={row.model} onChange={(v) => set(row.key, "model", v)} dir="ltr" monospace disabled={off} testId={`prices-row-${row.key}-model`} />
                {PRICE_FIELDS.map((f) => (
                  <TextInputField key={f} label={t(`settings.prices.fields.${f}`)} value={row[f]} onChange={(v) => set(row.key, f, v)} type="number" dir="ltr" disabled={off} testId={`prices-row-${row.key}-${f}`} />
                ))}
                <TextInputField
                  label={t("settings.prices.fields.context_window")}
                  value={row.window}
                  onChange={(v) => set(row.key, "window", v)}
                  type="number"
                  dir="ltr"
                  disabled={off}
                  testId={`prices-row-${row.key}-context_window`}
                />
                {staff && (
                  <IconAction
                    label={t("settings.prices.remove", { model: row.model })}
                    onClick={() => setRows((all) => all.filter((r) => r.key !== row.key))}
                    disabled={busy}
                    color="error"
                    testId={`prices-row-${row.key}-remove`}
                  >
                    <DeleteOutlineRoundedIcon fontSize="small" />
                  </IconAction>
                )}
              </Box>
            </Paper>
          ))}
        </Stack>
        <Typography variant="caption" sx={{ color: "text.secondary" }} data-testid="prices-window-help">{t("settings.prices.windowHelp")}</Typography>
        {staff && (
          <Box>
            <Button
              variant="outlined"
              startIcon={<AddRoundedIcon />}
              disabled={busy}
              onClick={() => {
                setRows((all) => [...all, { key: nextKey, model: "", window: "", input: "", cache_read: "", cache_write_5m: "", cache_write_1h: "", output: "" }]);
                setNextKey((n) => n + 1);
              }}
              data-testid="prices-add"
            >
              {t("settings.prices.add")}
            </Button>
          </Box>
        )}
        <Box sx={{ maxWidth: 360 }}>
          <TextInputField label={t("settings.prices.k")} helperText={t("settings.prices.kHelp")} value={k} onChange={setK} type="number" dir="ltr" disabled={off} testId="prices-k" />
        </Box>
        <Box component="section" aria-labelledby="prices-resume-title" data-testid="prices-resume">
          <Typography variant="subtitle2" component="h3" id="prices-resume-title">{t("settings.prices.resume")}</Typography>
          <Typography variant="body2" sx={{ color: "text.secondary", mb: 1.5 }}>{t("settings.prices.resumeIntro")}</Typography>
          <Box sx={{ display: "grid", gap: 2, gridTemplateColumns: { xs: "1fr", sm: "1fr 1fr" }, maxWidth: 720, alignItems: "start" }}>
            <TextInputField
              label={t("settings.prices.resumeShort")}
              helperText={t("settings.prices.resumeShortHelp", { n: grouped(initial.resume_defaults.short) })}
              value={short}
              onChange={setShort}
              type="number"
              dir="ltr"
              disabled={off}
              testId="prices-resume-short"
            />
            <TextInputField
              label={t("settings.prices.resumeLong")}
              helperText={t("settings.prices.resumeLongHelp", { n: grouped(initial.resume_defaults.long) })}
              value={long}
              onChange={setLong}
              type="number"
              dir="ltr"
              disabled={off}
              testId="prices-resume-long"
            />
          </Box>
        </Box>
        <Box component="section" aria-labelledby="prices-context-title" data-testid="prices-context">
          <Typography variant="subtitle2" component="h3" id="prices-context-title">{t("settings.prices.context")}</Typography>
          <Typography variant="body2" sx={{ color: "text.secondary", mb: 1.5 }}>{t("settings.prices.contextIntro")}</Typography>
          <Box sx={{ display: "grid", gap: 2, gridTemplateColumns: { xs: "1fr", sm: "1fr 1fr" }, maxWidth: 720, alignItems: "start" }}>
            <TextInputField
              label={t("settings.prices.contextWarn")}
              helperText={t("settings.prices.contextWarnHelp", { n: initial.context_defaults.warn })}
              value={warn}
              onChange={setWarn}
              type="number"
              dir="ltr"
              disabled={off}
              testId="prices-context-warn"
            />
            <TextInputField
              label={t("settings.prices.contextHigh")}
              helperText={t("settings.prices.contextHighHelp", { n: initial.context_defaults.high })}
              value={high}
              onChange={setHigh}
              type="number"
              dir="ltr"
              disabled={off}
              testId="prices-context-high"
            />
          </Box>
        </Box>
        {refused !== null && (
          <InlineAlert severity="error" title={t("settings.prices.refused")} testId="prices-refused">
            <span dir="auto">{refused}</span>
          </InlineAlert>
        )}
        {staff && (
          <Box>
            <Button type="submit" variant="contained" disabled={busy} aria-busy={busy || undefined} data-testid="prices-save">
              {t("settings.prices.save")}
            </Button>
          </Box>
        )}
      </Stack>
    </Box>
  );
}
