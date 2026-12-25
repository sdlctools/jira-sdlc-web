import { useState } from "react";
import { Link as RouterLink } from "react-router";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Link from "@mui/material/Link";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import AddRoundedIcon from "@mui/icons-material/AddRounded";
import EditRoundedIcon from "@mui/icons-material/EditRounded";

import { refusalText } from "../../api/client";
import { addThread, closeThread, editThread, listThreads, reopenThread, type LeadThread, type ThreadFields } from "../../api/leadThreads";
import { FormDialog } from "../../design-system/components/dialogs";
import { InlineAlert, StateBadge } from "../../design-system/components/feedback";
import { SelectField, SettingsSection, TextInputField } from "../../design-system/components/forms";
import { DisclosureRow } from "../../design-system/components/lists";
import { EmptyState, LoadingLine } from "../../design-system/components/states";
import { IconAction } from "../../design-system/components/toolbars";
import { useUnsavedWorkGuard } from "../main/unsavedWork";
import { ageText } from "../projects/playgroundFormat";
import { ofFamilies, useEventRefresh } from "../shared/useEventRefresh";
import { useLoad } from "../shared/useLoad";
import { useNow } from "../shared/useNow";

/** Who a thread waits on, as its group: the user, the lead, or something else it names. */
type Side = "user" | "lead" | "else";
const SIDES: readonly Side[] = ["user", "lead", "else"];
const sideOf = (waitsOn: string): Side => (waitsOn === "user" || waitsOn === "lead" ? waitsOn : "else");

type Asking = { what: "add" } | { what: "edit" | "close"; thread: LeadThread };

/**
 * **The lead's open threads** (backlog 992), on the Lead page: what was agreed or promised and isn't finished, the ones
 * that wait on the user first, each with a link to what it hangs on. The user adds one, changes its words, closes it or
 * opens it again; the lead does the same with `jsw lead thread`, and is told what changed here. The closed ones are one
 * click away. Any `lead_thread.*` event reads the list again.
 */
export default function LeadThreads() {
  const { t } = useTranslation();
  const now = useNow(60_000);
  const [version, setVersion] = useState(0);
  const reload = () => setVersion((v) => v + 1);
  const loaded = useLoad(() => listThreads("open"), `lead-threads:${version}`);
  // The list as last read, while it is read again.
  const [kept, setKept] = useState(loaded.data);
  if (loaded.data !== undefined && kept !== loaded.data) setKept(loaded.data);
  const list = loaded.data ?? kept;
  const [asking, setAsking] = useState<Asking | null>(null);
  const [refused, setRefused] = useState<string | null>(null);
  useEventRefresh(ofFamilies(["lead_thread."]), reload);

  const reopen = (thread: LeadThread) => {
    setRefused(null);
    reopenThread(thread.id).then(reload, (cause: unknown) => setRefused(refusalText(cause)));
  };
  const open = list?.threads ?? [];

  return (
    <SettingsSection title={t("settings.lead.threads.title")} description={t("settings.lead.threads.intro")} testId="lead-threads">
      <Stack sx={{ gap: 2 }}>
        <Box>
          <Button size="small" variant="outlined" startIcon={<AddRoundedIcon />} onClick={() => setAsking({ what: "add" })} data-testid="lead-threads-add">
            {t("settings.lead.threads.add")}
          </Button>
        </Box>
        {loaded.error !== undefined && <InlineAlert severity="error" testId="lead-threads-error">{t("settings.lead.threads.error")}</InlineAlert>}
        {refused !== null && (
          <InlineAlert severity="error" title={t("settings.agents.refused")} testId="lead-threads-refused"><span dir="auto">{refused}</span></InlineAlert>
        )}
        {list === undefined && loaded.error === undefined && <LoadingLine testId="lead-threads-loading">{t("settings.lead.threads.loading")}</LoadingLine>}
        {list !== undefined && open.length === 0 && <EmptyState testId="lead-threads-empty">{t("settings.lead.threads.empty")}</EmptyState>}
        {SIDES.map((side) => {
          const rows = open.filter((thread) => sideOf(thread.waits_on) === side);
          return rows.length > 0 && (
            <Box component="section" key={side} aria-labelledby={`lead-threads-${side}`} data-testid={`lead-threads-${side}`}>
              <Typography variant="subtitle1" component="h3" id={`lead-threads-${side}`} sx={{ fontWeight: 600 }}>
                {t(`settings.lead.threads.side.${side}`, { count: rows.length })}
              </Typography>
              <Box component="ul" sx={{ listStyle: "none", m: 0, p: 0 }}>
                {rows.map((thread) => (
                  <ThreadRow key={thread.id} thread={thread} now={now} onEdit={() => setAsking({ what: "edit", thread })} onClose={() => setAsking({ what: "close", thread })} />
                ))}
              </Box>
            </Box>
          );
        })}
        {list !== undefined && list.counts.closed > 0 && (
          <DisclosureRow title={t("settings.lead.threads.closed", { count: list.counts.closed })} testId="lead-threads-closed">
            <ClosedThreads version={version} now={now} total={list.counts.closed} onReopen={reopen} />
          </DisclosureRow>
        )}
      </Stack>
      {asking !== null && asking.what !== "close" && (
        <ThreadDialog thread={asking.what === "edit" ? asking.thread : null} onClose={() => setAsking(null)} onSaved={() => { setAsking(null); reload(); }} />
      )}
      {asking !== null && asking.what === "close" && (
        <CloseDialog thread={asking.thread} onClose={() => setAsking(null)} onSaved={() => { setAsking(null); reload(); }} />
      )}
    </SettingsSection>
  );
}

/** The closed ones, read when opened: the last closed first, the newest hundred. */
function ClosedThreads({ version, now, total, onReopen }: { version: number; now: number; total: number; onReopen: (thread: LeadThread) => void }) {
  const { t } = useTranslation();
  const loaded = useLoad(() => listThreads("closed"), `lead-threads-closed:${version}`);
  const [kept, setKept] = useState(loaded.data);
  if (loaded.data !== undefined && kept !== loaded.data) setKept(loaded.data);
  const rows = (loaded.data ?? kept)?.threads;
  if (loaded.error !== undefined) return <InlineAlert severity="error" testId="lead-threads-closed-error">{t("settings.lead.threads.error")}</InlineAlert>;
  if (rows === undefined) return <LoadingLine testId="lead-threads-closed-loading">{t("settings.lead.threads.loading")}</LoadingLine>;
  return (
    <>
      <Box component="ul" aria-label={t("settings.lead.threads.closedLabel")} sx={{ listStyle: "none", m: 0, p: 0 }}>
        {rows.map((thread) => <ThreadRow key={thread.id} thread={thread} now={now} onReopen={() => onReopen(thread)} />)}
      </Box>
      {rows.length < total && (
        <Typography variant="caption" sx={{ color: "text.secondary" }} data-testid="lead-threads-closed-more">
          {t("settings.lead.threads.closedMore", { shown: rows.length, total })}
        </Typography>
      )}
    </>
  );
}

type ThreadRowProps = { thread: LeadThread; now: number; onEdit?: () => void; onClose?: () => void; onReopen?: () => void };

/** One thread: its words, what it hangs on, who opened (or closed) it and when, and what can be done with it. */
function ThreadRow({ thread, now, onEdit, onClose, onReopen }: ThreadRowProps) {
  const { t, i18n } = useTranslation();
  const testId = `lead-thread-${thread.id}`;
  const closed = thread.status === "closed";
  const when = (at: string) => (
    <Box component="time" dateTime={at} title={new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium", timeStyle: "short" }).format(new Date(at))}>
      {ageText(at, now, i18n.language)}
    </Box>
  );
  return (
    <Box component="li" data-testid={testId} sx={{ display: "flex", flexWrap: "wrap", alignItems: "flex-start", columnGap: 2, rowGap: 0.5, py: 1.25, borderBottom: 1, borderColor: "divider" }}>
      <Stack sx={{ flex: "1 1 18rem", minWidth: 0, gap: 0.5 }}>
        <Typography variant="body1" dir="auto" sx={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }} id={`${testId}-text`} data-testid={`${testId}-text`}>{thread.text}</Typography>
        {closed && (
          <Typography variant="body2" data-testid={`${testId}-ending`}>
            {thread.ending === "" ? t("settings.lead.threads.noEnding") : <>{t("settings.lead.threads.ended")}{" "}<span dir="auto">{thread.ending}</span></>}
          </Typography>
        )}
        <Stack direction="row" sx={{ flexWrap: "wrap", alignItems: "center", columnGap: 1.5, rowGap: 0.25, color: "text.secondary", typography: "body2" }}>
          {!closed && sideOf(thread.waits_on) === "else" && (
            <span data-testid={`${testId}-waits`}>{t("settings.lead.threads.waitsOn")}{" "}<span dir="auto">{thread.waits_on}</span></span>
          )}
          {thread.link !== null && <ThreadLinkText thread={thread} testId={`${testId}-link`} />}
          {thread.may_be_finished && <StateBadge state="done" label={t("settings.lead.threads.mayBeFinished")} size="small" testId={`${testId}-may-be-finished`} />}
          <span data-testid={`${testId}-by`}>
            {closed ? t("settings.lead.threads.closedBy") : t("settings.lead.threads.openedBy")}{" "}
            <span dir="auto">{closed ? thread.closed_by : thread.by}</span>{", "}{when(closed ? thread.closed_at ?? thread.created : thread.created)}
          </span>
          {thread.user_change !== "" && <span data-testid={`${testId}-unread`}>{t("settings.lead.threads.unread")}</span>}
        </Stack>
      </Stack>
      <Stack direction="row" sx={{ alignItems: "center", gap: 0.5, flex: "none", marginInlineStart: { xs: -1, sm: 0 } }}>
        {onEdit !== undefined && (
          <IconAction label={t("settings.lead.threads.edit")} onClick={onEdit} testId={`${testId}-edit`}><EditRoundedIcon fontSize="small" /></IconAction>
        )}
        {onClose !== undefined && <Button size="small" onClick={onClose} aria-describedby={`${testId}-text`} data-testid={`${testId}-close`}>{t("settings.lead.threads.close")}</Button>}
        {onReopen !== undefined && <Button size="small" onClick={onReopen} aria-describedby={`${testId}-text`} data-testid={`${testId}-reopen`}>{t("settings.lead.threads.reopen")}</Button>}
      </Stack>
    </Box>
  );
}

/** What it hangs on: its kind and name linked to its page, and its own status beside it. */
function ThreadLinkText({ thread, testId }: { thread: LeadThread; testId: string }) {
  const { t } = useTranslation();
  const link = thread.link!;
  const text = (
    <>
      {link.kind !== "issue" && link.kind !== "page" && <>{t(`settings.lead.threads.kind.${link.kind}`)}{" "}</>}
      <span dir="ltr">{link.label}</span>
      {link.title !== "" && <>{": "}<span dir="auto">{link.title}</span></>}
    </>
  );
  return (
    <Box component="span" sx={{ minWidth: 0, overflowWrap: "anywhere" }}>
      {link.path !== "" ? <Link component={RouterLink} to={link.path} data-testid={testId}>{text}</Link>
        : link.url !== "" ? <Link href={link.url} target="_blank" rel="noreferrer" data-testid={testId}>{text}</Link>
          : <span data-testid={testId}>{text}{" "}{t("settings.lead.threads.gone")}</span>}
      {link.state !== "" && <>{" · "}<span dir="auto" data-testid={`${testId}-state`}>{link.state}</span></>}
    </Box>
  );
}

type DialogProps = { onClose: () => void; onSaved: () => void };

/** A new thread, or one's words, who it waits on and what it hangs on. */
function ThreadDialog({ thread, onClose, onSaved }: DialogProps & { thread: LeadThread | null }) {
  const { t } = useTranslation();
  const [text, setText] = useState(thread?.text ?? "");
  const [side, setSide] = useState<Side>(sideOf(thread?.waits_on ?? "lead"));
  const [other, setOther] = useState(side === "else" ? thread?.waits_on ?? "" : "");
  const [ref, setRef] = useState(thread?.ref ?? "");
  const [busy, setBusy] = useState(false);
  const [refused, setRefused] = useState<string | null>(null);
  const waitsOn = side === "else" ? other.trim() : side;
  const fields: ThreadFields = { text: text.trim(), waits_on: waitsOn, ref: ref.trim() };
  // Only what they changed is sent: the lead may have changed the rest since the dialog opened, and that stays.
  const changed: Partial<ThreadFields> = thread === null ? fields : {
    ...(fields.text !== thread.text && { text: fields.text }),
    ...(waitsOn !== thread.waits_on && { waits_on: waitsOn }),
    ...(fields.ref !== thread.ref && { ref: fields.ref }),
  };
  const dirty = thread === null ? fields.text !== "" || fields.ref !== "" : Object.keys(changed).length > 0;
  useUnsavedWorkGuard(dirty);
  const save = () => {
    setBusy(true);
    setRefused(null);
    (thread === null ? addThread(fields) : editThread(thread.id, changed)).then(onSaved, (cause: unknown) => { setRefused(refusalText(cause)); setBusy(false); });
  };
  return (
    <FormDialog open onClose={onClose} onSubmit={save} width="sm" busy={busy} testId="lead-thread-form"
      title={thread === null ? t("settings.lead.threads.addTitle") : t("settings.lead.threads.editTitle")}
      submitLabel={thread === null ? t("settings.lead.threads.add") : t("settings.lead.threads.save")} cancelLabel={t("register.cancel")}
      submitDisabled={fields.text === "" || waitsOn === "" || !dirty}>
      <Box sx={{ pt: 0.5 }}>{/* room for the first field's label, which the dialog's edge cuts otherwise */}
        <TextInputField label={t("settings.lead.threads.field.text")} helperText={t("settings.lead.threads.field.textHelp")} value={text} onChange={setText}
          multiline rows={3} dir="auto" disabled={busy} testId="lead-thread-form-text" />
      </Box>
      <SelectField label={t("settings.lead.threads.field.waitsOn")} value={side} onChange={(v) => setSide(v as Side)} disabled={busy} fullWidth
        options={SIDES.map((id) => ({ value: id, label: t(`settings.lead.threads.waits.${id}`) }))} testId="lead-thread-form-waits" />
      {side === "else" && (
        <TextInputField label={t("settings.lead.threads.field.other")} helperText={t("settings.lead.threads.field.otherHelp")} value={other} onChange={setOther}
          dir="auto" disabled={busy} testId="lead-thread-form-other" />
      )}
      <TextInputField label={t("settings.lead.threads.field.ref")} helperText={t("settings.lead.threads.field.refHelp")} value={ref} onChange={setRef}
        dir="ltr" disabled={busy} testId="lead-thread-form-ref" />
      {refused !== null && <InlineAlert severity="error" title={t("settings.agents.refused")} testId="lead-thread-form-refused"><span dir="auto">{refused}</span></InlineAlert>}
    </FormDialog>
  );
}

/** Close one: how it ended, in a few words, or nothing. */
function CloseDialog({ thread, onClose, onSaved }: DialogProps & { thread: LeadThread }) {
  const { t } = useTranslation();
  const [ending, setEnding] = useState("");
  const [busy, setBusy] = useState(false);
  const [refused, setRefused] = useState<string | null>(null);
  const save = () => {
    setBusy(true);
    setRefused(null);
    closeThread(thread.id, ending.trim()).then(onSaved, (cause: unknown) => { setRefused(refusalText(cause)); setBusy(false); });
  };
  return (
    <FormDialog open onClose={onClose} onSubmit={save} width="sm" busy={busy} testId="lead-thread-close-form"
      title={t("settings.lead.threads.closeTitle")} submitLabel={t("settings.lead.threads.closeIt")} cancelLabel={t("register.cancel")}>
      <Typography variant="body2" dir="auto" sx={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{thread.text}</Typography>
      <TextInputField label={t("settings.lead.threads.field.ending")} helperText={t("settings.lead.threads.field.endingHelp")} value={ending} onChange={setEnding}
        dir="auto" disabled={busy} testId="lead-thread-close-form-ending" />
      {refused !== null && <InlineAlert severity="error" title={t("settings.agents.refused")} testId="lead-thread-close-form-refused"><span dir="auto">{refused}</span></InlineAlert>}
    </FormDialog>
  );
}
