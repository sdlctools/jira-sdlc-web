import { useState } from "react";
import { Link as RouterLink } from "react-router";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Link from "@mui/material/Link";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import LinkOffRoundedIcon from "@mui/icons-material/LinkOffRounded";

import { refusalText } from "../../api/client";
import { linkToEpic, listEpics, unlinkFromEpic, type EpicLinkKind, type EpicRef } from "../../api/epics";
import { InlineAlert } from "../../design-system/components/feedback";
import { SelectField } from "../../design-system/components/forms";
import { IconAction } from "../../design-system/components/toolbars";
import { useLoad } from "./useLoad";

type Props = {
  slug: string;
  kind: Exclude<EpicLinkKind, "ref">;
  id: number;
  epic: EpicRef | null;
  /** Staff, or the lead: who links and unlinks (`plan`). */
  staff: boolean;
  /** After a link or an unlink: read the thing again. */
  onChanged: () => void;
  testId: string;
};

/**
 * **The epic an idea, a backlog item, a request or a job is on** (JSW-76), on its own page: a link to the epic's page,
 * and for staff, linking it to one of the project's epics (moving it, when it is on another) or taking it off.
 */
export default function EpicField({ slug, kind, id, epic, staff, onChanged, testId }: Props) {
  const { t } = useTranslation();
  const [picked, setPicked] = useState("");
  const [busy, setBusy] = useState(false);
  const [refused, setRefused] = useState<string | null>(null);
  const loaded = useLoad(() => (staff ? listEpics(slug) : Promise.resolve({ epics: [], count: 0 })), `epic-field:${slug}:${staff}`);
  const act = (call: () => Promise<unknown>) => {
    setBusy(true);
    setRefused(null);
    call().then(() => { setPicked(""); onChanged(); }, (cause: unknown) => setRefused(refusalText(cause))).finally(() => setBusy(false));
  };
  const options = (loaded.data?.epics ?? []).filter((e) => e.key !== epic?.key).map((e) => ({ value: e.key, label: `${e.key} ${e.summary}` }));

  return (
    <Box data-testid={testId}>
      <Stack direction="row" sx={{ gap: 0.5, alignItems: "center", flexWrap: "wrap" }}>
        <Typography variant="body2" sx={{ color: "text.secondary" }}>{t("epics.field.label")}</Typography>
        {epic === null ? (
          <Typography variant="body2" data-testid={`${testId}-none`}>{t("epics.field.none")}</Typography>
        ) : (
          <>
            <Link component={RouterLink} to={`/epics/${epic.key}`} variant="body2" data-testid={`${testId}-link`}>
              <Box component="span" dir="ltr">{epic.key}</Box> <Box component="span" dir="auto">{epic.summary}</Box>
            </Link>
            {staff && (
              <IconAction label={t("epics.field.unlink", { key: epic.key })} disabled={busy}
                onClick={() => act(() => unlinkFromEpic(epic.key, kind, id))} testId={`${testId}-unlink`}>
                <LinkOffRoundedIcon fontSize="small" />
              </IconAction>
            )}
          </>
        )}
      </Stack>
      {staff && options.length > 0 && (
        <Stack direction="row" sx={{ gap: 1, alignItems: "center", flexWrap: "wrap", mt: 1 }}>
          <Box sx={{ minWidth: 220, flexGrow: 1 }}>
            <SelectField label={epic === null ? t("epics.field.pick") : t("epics.field.move")} value={picked} onChange={setPicked}
              options={options} optionDir="auto" fullWidth testId={`${testId}-pick`} />
          </Box>
          <Button size="small" variant="outlined" disabled={busy || picked === ""} onClick={() => act(() => linkToEpic(picked, kind, id))} data-testid={`${testId}-save`}>
            {epic === null ? t("epics.field.link") : t("epics.field.moveTo")}
          </Button>
        </Stack>
      )}
      {refused !== null && (
        <InlineAlert severity="error" title={t("epics.refused")} testId={`${testId}-refused`}><span dir="auto">{refused}</span></InlineAlert>
      )}
    </Box>
  );
}
