import { useEffect, useState } from "react";
import { Link as RouterLink } from "react-router";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Link from "@mui/material/Link";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import PlayArrowRoundedIcon from "@mui/icons-material/PlayArrowRounded";

import { refusalText } from "../../api/client";
import {
  getCheck,
  requestCheck,
  type CheckRow,
  type CheckRowStatus,
  type CheckSection,
  type SectionState,
  type StatusCheck,
} from "../../api/setup";
import { InlineAlert, StateBadge, type StateBadgeState } from "../../design-system/components/feedback";
import { ExpandableRow, type ExpandableRowTone } from "../../design-system/components/lists";
import { ofFamilies, useEventRefresh } from "../shared/useEventRefresh";
import { rowTarget, setupPath } from "./setupSections";

/** How often a queued or running check is asked again, only while the event stream is down. */
export const CHECK_POLL_MS = 3000;

const ROW_STATE: Record<CheckRowStatus, StateBadgeState> = { OK: "done", FAIL: "failed", WARN: "waiting", INFO: "idle" };
const SECTION_STATE: Record<SectionState, StateBadgeState> = { ok: "done", fail: "failed", warn: "waiting", unchecked: "idle", info: "idle" };
const SECTION_TONE: Record<SectionState, ExpandableRowTone> = { ok: "success", fail: "error", warn: "warning", unchecked: "neutral", info: "neutral" };
const CHECK_STATE: Record<StatusCheck["status"], StateBadgeState> = { queued: "waiting", running: "running", done: "done", failed: "failed" };

/** `onChange`: every new state of the check, for the parts of the tab that read its rows. */
type Props = { slug: string; initial: StatusCheck | null; staff: boolean; canRun: boolean; onChange?: (check: StatusCheck | null) => void };

/**
 * **The checklist is statuscheck**: its rows, grouped into `jst-install`'s four sections (and the
 * rows about running an issue, apart), each FAIL row with the script's own remedy under it, and a link to the Setup
 * section that fixes it when one does (JSW-49, `setupSections.ts`). The app
 * judges nothing itself. A check runs in Dagster; its events make this read it again (a poll while it is queued or
 * running and the event stream is down).
 */
export default function SetupChecklist({ slug, initial, staff, canRun, onChange }: Props) {
  const { t, i18n } = useTranslation();
  const [check, setCheck] = useState(initial);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const live = check?.status === "queued" || check?.status === "running";

  useEffect(() => {
    onChange?.(check);
    // Only a new check matters, not a new callback.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [check]);

  // The check's events say when to read it again (JSW-42); a poll only while the stream is down.
  useEventRefresh(ofFamilies(["statuscheck."], slug), () => void getCheck(slug).then(setCheck, () => undefined),
    { active: live, fallbackMs: CHECK_POLL_MS });

  const run = async () => {
    setBusy(true);
    setError(null);
    try {
      setCheck(await requestCheck(slug));
    } catch (cause) {
      setError(refusalText(cause));
    } finally {
      setBusy(false);
    }
  };

  const when = (v: string | null) => (v === null ? "" : new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium", timeStyle: "short" }).format(new Date(v)));

  return (
    <Box component="section" aria-labelledby="setup-checklist-title" data-testid="setup-checklist">
      <Stack direction="row" sx={{ alignItems: "center", gap: 2, flexWrap: "wrap", mb: 1 }}>
        <Typography variant="h6" component="h2" id="setup-checklist-title">{t("setup.checklist.title")}</Typography>
        {check !== null && (
          <StateBadge state={CHECK_STATE[check.status]} label={t(`setup.checklist.status.${check.status}`)} testId="setup-check-status" />
        )}
        <Box sx={{ flexGrow: 1 }} />
        {staff && (
          <Button
            variant="outlined"
            startIcon={<PlayArrowRoundedIcon />}
            onClick={() => void run()}
            disabled={busy || live || !canRun}
            data-testid="setup-run-check"
          >
            {t("setup.checklist.run")}
          </Button>
        )}
      </Stack>
      <Typography variant="body2" sx={{ color: "text.secondary", mb: 2 }}>{t("setup.checklist.intro")}</Typography>
      {error !== null && (
        <InlineAlert severity="error" title={t("setup.checklist.refused")} testId="setup-check-refused">
          <span dir="auto">{error}</span>
        </InlineAlert>
      )}
      {check === null ? (
        <Typography sx={{ color: "text.secondary" }} data-testid="setup-check-none">{t("setup.checklist.none")}</Typography>
      ) : (
        <Stack sx={{ gap: 1 }}>
          <Typography variant="caption" sx={{ color: "text.secondary" }} data-testid="setup-check-meta">
            {check.finished !== null
              ? t("setup.checklist.finished", { when: when(check.finished) })
              : live
                ? t(`setup.checklist.live.${check.status}`)
                : ""}
            {check.plugin_sha !== "" && (
              <>
                {" · "}
                {t("setup.checklist.plugin")}{" "}
                <Box component="code" dir="ltr">{check.plugin_sha.slice(0, 10)}</Box>
              </>
            )}
          </Typography>
          {check.error !== "" && (
            <InlineAlert severity="error" title={t("setup.checklist.failed")} testId="setup-check-error">
              <span dir="auto">{check.error}</span>
            </InlineAlert>
          )}
          {check.base_sync !== null && check.base_sync.behind > 0 && (
            <InlineAlert severity="warning" title={t("setup.checklist.behindTitle")} testId="setup-check-behind">
              {t("setup.checklist.behind", { count: check.base_sync.behind, base: check.base_sync.base })}
            </InlineAlert>
          )}
          {check.sections.map((section) => <Section key={section.id} slug={slug} section={section} />)}
        </Stack>
      )}
    </Box>
  );
}

function Section({ slug, section }: { slug: string; section: CheckSection }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(section.state === "fail" || section.state === "warn");
  const counts = { fail: 0, warn: 0 };
  for (const row of section.rows) {
    if (row.status === "FAIL") counts.fail += 1;
    if (row.status === "WARN") counts.warn += 1;
  }
  return (
    <ExpandableRow
      badge={<StateBadge state={SECTION_STATE[section.state]} label={t(`setup.checklist.state.${section.state}`)} variant="icon" testId={`setup-section-${section.id}-state`} />}
      title={t(`setup.sections.${section.id}.title`)}
      preview={t(`setup.sections.${section.id}.help`)}
      trailing={
        <Typography variant="caption" sx={{ color: "text.secondary" }} data-testid={`setup-section-${section.id}-counts`}>
          {section.rows.length === 0 ? t("setup.checklist.noRows") : t("setup.checklist.counts", { rows: section.rows.length, fail: counts.fail, warn: counts.warn })}
        </Typography>
      }
      tone={SECTION_TONE[section.state]}
      expanded={open}
      onChange={setOpen}
      headingLevel={3}
      testId={`setup-section-${section.id}`}
    >
      <Box component="ul" sx={{ listStyle: "none", p: 0, m: 0, display: "flex", flexDirection: "column", gap: 1.5 }}>
        {section.rows.map((row) => <Row key={`${row.name}:${row.role ?? ""}`} slug={slug} row={row} sectionId={section.id} />)}
      </Box>
    </ExpandableRow>
  );
}

function Row({ slug, row, sectionId }: { slug: string; row: CheckRow; sectionId: CheckSection["id"] }) {
  const { t } = useTranslation();
  const healthcheck = sectionId === "healthcheck";
  // A failing row a form here fixes links to its section, at the form.
  const target = row.status === "FAIL" ? rowTarget(row.name, sectionId) : null;
  const id = `setup-row-${row.name}${row.role && !healthcheck ? `-${row.role}` : ""}`;
  return (
    <Box component="li" data-testid={id} data-status={row.status}>
      <Stack direction="row" sx={{ alignItems: "center", gap: 1, flexWrap: "wrap" }}>
        <StateBadge state={ROW_STATE[row.status]} label={t(`setup.checklist.row.${row.status}`)} variant="text" size="small" testId={`${id}-status`} />
        {healthcheck ? (
          <Typography variant="body2" sx={{ fontWeight: 600 }}>{t(`setup.roles.${row.name}`, { defaultValue: row.name })}</Typography>
        ) : (
          <Box component="code" dir="ltr" sx={{ fontWeight: 600, fontSize: "body2.fontSize" }}>{row.name}</Box>
        )}
        {row.role !== null && !healthcheck && (
          <Typography variant="caption" sx={{ color: "text.secondary" }}>{t("setup.checklist.asRole", { role: t(`setup.roles.${row.role}`, { defaultValue: row.role }) })}</Typography>
        )}
      </Stack>
      {row.detail !== "" && (
        <Typography variant="body2" dir="auto" sx={{ color: "text.secondary", paddingInlineStart: 3.5, overflowWrap: "anywhere" }}>{row.detail}</Typography>
      )}
      {row.remedy !== "" && (
        <Box sx={{ paddingInlineStart: 3.5, mt: 0.5 }}>
          <InlineAlert severity="warning" dense title={t("setup.checklist.remedy")} testId={`${id}-remedy`}>
            <span dir="auto">{row.remedy}</span>
          </InlineAlert>
        </Box>
      )}
      {target !== null && (
        <Typography variant="body2" sx={{ paddingInlineStart: 3.5, mt: 0.5 }}>
          <Link component={RouterLink} to={setupPath(slug, target.section, target.anchor)} data-testid={`${id}-fix`}>
            {t("setup.checklist.fixIn", { section: t(`setup.tabs.${target.section}`) })}
          </Link>
        </Typography>
      )}
    </Box>
  );
}
