import { useState } from "react";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Chip from "@mui/material/Chip";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";

import { refusalText } from "../../api/client";
import { AGENT_ROLES, type AgentRole, type PlanEdit, type PlanNode } from "../../api/jobs";
import { FormDialog } from "../../design-system/components/dialogs";
import { InlineAlert } from "../../design-system/components/feedback";
import { CheckboxField, SelectField, TextInputField } from "../../design-system/components/forms";
import { MarkdownText } from "../../design-system/patterns/content";
import { applyEdits } from "../../lib/jobs/plan";

type Props = {
  proposed: PlanNode[];
  /** The user may answer it (a staff session; a terminal job's too, JSW-100: its conversation can't). */
  canAnswer: boolean;
  /** Shown before the intro: whose plan it is (a terminal job's conversation proposed it). */
  byline?: string;
  onRun: (edits: PlanEdit[]) => Promise<void>;
  onRevise: (note: string) => Promise<void>;
  testId: string;
};

const sizeText = (size: PlanNode["size"]) => (size === null || size === "" ? "" : String(size));

/**
 * **The plan card** (JSW-62): the plan the job's manager proposed, which the user shapes before anything runs. Each
 * node shows its title, size and seat, its brief one click away; the user merges the nodes they select, drops one, adds
 * one, changes a node's seat, undoes the last edit, then presses **Run** (the edits go to the server, which applies
 * them and records the plan as run), or sends the plan back to the manager with a note (**Revise with a note**). The
 * card shows the plan as it will run, from the same edits (`lib/jobs/plan.ts`).
 */
export default function PlanCard({ proposed, canAnswer, byline, onRun, onRevise, testId }: Props) {
  const { t } = useTranslation();
  const [edits, setEdits] = useState<PlanEdit[]>([]);
  const [selected, setSelected] = useState<string[]>([]);
  const [open, setOpen] = useState<Set<string>>(new Set());
  const [adding, setAdding] = useState<{ title: string; brief: string; role: AgentRole } | null>(null);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const plan = applyEdits(proposed, edits);
  // Only the plan's nodes are selected: an Undo can take away a node that was ticked (an added one, a merge's).
  const picked = selected.filter((id) => plan.some((node) => node.id === id));
  const edit = (more: PlanEdit) => {
    setEdits((before) => [...before, more]);
    setSelected([]);
  };
  const act = async (what: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    try {
      await what();
    } catch (cause) {
      setError(refusalText(cause));
    } finally {
      setBusy(false);
    }
  };
  const headingId = `${testId}-title`;
  const roleOptions = AGENT_ROLES.map((role) => ({ value: role, label: t(`teams.roles.${role}`) }));

  return (
    <Paper variant="outlined" role="group" aria-labelledby={headingId} data-testid={testId} sx={{ p: 2, borderColor: "warning.main" }}>
      <Stack sx={{ gap: 1.5 }}>
        <Typography id={headingId} variant="subtitle1" component="h3" sx={{ fontWeight: 600 }}>{t("jobs.card.title")}</Typography>
        <Typography variant="body2" sx={{ color: "text.secondary" }}>{[byline, t("jobs.card.intro"), t("jobs.card.selectHelp")].filter(Boolean).join(" ")}</Typography>
        <Stack component="ol" sx={{ gap: 1, m: 0, p: 0, listStyle: "none" }} data-testid={`${testId}-nodes`}>
          {plan.map((node) => {
            const id = `${testId}-node-${node.id}`;
            const shown = open.has(node.id);
            return (
              <Paper component="li" key={node.id} variant="outlined" data-testid={id} sx={{ p: 1.5 }}>
                <Stack direction="row" sx={{ gap: 1, alignItems: "center", flexWrap: "wrap" }}>
                  {canAnswer ? (
                    // The node's title is the box's label: ticking it selects the node to merge.
                    <CheckboxField
                      label={node.title}
                      checked={picked.includes(node.id)}
                      onChange={(on) => setSelected((before) => (on ? [...before, node.id] : before.filter((n) => n !== node.id)))}
                      size="small"
                      testId={`${id}-select`}
                    />
                  ) : (
                    <Typography variant="body2" component="span" dir="auto" sx={{ fontWeight: 600 }}>{node.title}</Typography>
                  )}
                  <Typography variant="caption" component="span" dir="ltr" sx={{ color: "text.secondary", fontFamily: "monospace" }}>{node.id}</Typography>
                  {sizeText(node.size) && <Chip size="small" variant="outlined" label={<span dir="ltr">{sizeText(node.size)}</span>} data-testid={`${id}-size`} />}
                  {node.added && <Chip size="small" color="info" variant="outlined" label={t("jobs.card.added")} />}
                  {node.merged && <Typography variant="caption" dir="ltr" sx={{ color: "text.secondary" }}>{t("jobs.card.mergedFrom", { nodes: node.merged.join(", ") })}</Typography>}
                  <Box sx={{ flexGrow: 1 }} />
                  {canAnswer ? (
                    <Box sx={{ minWidth: 160 }}>
                      <SelectField
                        label={t("jobs.card.role", { title: node.title })}
                        value={node.role}
                        onChange={(role) => edit({ op: "edit", node: node.id, role: role as AgentRole })}
                        options={roleOptions}
                        fullWidth
                        testId={`${id}-role`}
                      />
                    </Box>
                  ) : (
                    <Chip size="small" label={t(`teams.roles.${node.role}`)} />
                  )}
                  <Button size="small" aria-expanded={shown} aria-controls={`${id}-brief`} data-testid={`${id}-brief-toggle`}
                    onClick={() => setOpen((before) => { const next = new Set(before); if (shown) next.delete(node.id); else next.add(node.id); return next; })}>
                    {shown ? t("jobs.card.hideBrief") : t("jobs.card.brief")}
                  </Button>
                  {canAnswer && (
                    <Button size="small" color="error" disabled={plan.length < 2} aria-label={t("jobs.card.dropOne", { title: node.title })}
                      onClick={() => edit({ op: "drop", node: node.id })} data-testid={`${id}-drop`}>
                      {t("jobs.card.drop")}
                    </Button>
                  )}
                </Stack>
                {shown && (
                  <Box id={`${id}-brief`} dir="auto" sx={{ mt: 1, p: 1, bgcolor: "background.default", borderRadius: 1 }} data-testid={`${id}-brief`}>
                    <MarkdownText markdown={node.brief} dense testId={`${id}-brief-text`} />
                  </Box>
                )}
              </Paper>
            );
          })}
        </Stack>
        <Typography variant="body2" data-testid={`${testId}-count`}>{t("jobs.card.nodes", { count: plan.length })}</Typography>
        {error !== null && <InlineAlert severity="error" testId={`${testId}-error`}><span dir="auto">{error}</span></InlineAlert>}
        {canAnswer && (
          <>
            <Stack direction="row" sx={{ gap: 1, flexWrap: "wrap" }}>
              <Button variant="outlined" size="small" disabled={picked.length < 2 || busy} onClick={() => edit({ op: "merge", nodes: picked })} data-testid={`${testId}-merge`}>
                {t("jobs.card.merge", { count: picked.length })}
              </Button>
              <Button variant="outlined" size="small" disabled={busy} onClick={() => setAdding({ title: "", brief: "", role: "reviewer" })} data-testid={`${testId}-add`}>
                {t("jobs.card.add")}
              </Button>
              <Button size="small" disabled={edits.length === 0 || busy} onClick={() => { setEdits((before) => before.slice(0, -1)); setSelected([]); }} data-testid={`${testId}-undo`}>
                {t("jobs.card.undo")}
              </Button>
              <Box sx={{ flexGrow: 1 }} />
              <Button variant="contained" disabled={busy} onClick={() => act(() => onRun(edits))} data-testid={`${testId}-run`}>
                {t("jobs.card.run")}
              </Button>
            </Stack>
            <TextInputField label={t("jobs.card.noteLabel")} value={note} onChange={setNote} helperText={t("jobs.card.noteHelp")} multiline dir="auto" disabled={busy} testId={`${testId}-note`} />
            <Box>
              <Button variant="outlined" disabled={busy || note.trim() === ""} onClick={() => act(() => onRevise(note.trim()))} data-testid={`${testId}-revise`}>
                {t("jobs.card.revise")}
              </Button>
            </Box>
          </>
        )}
      </Stack>
      {adding !== null && (
        <FormDialog
          open
          onClose={() => setAdding(null)}
          onSubmit={() => {
            edit({ op: "add", title: adding.title.trim(), brief: adding.brief.trim(), role: adding.role });
            setAdding(null);
          }}
          title={t("jobs.card.addTitle")}
          submitLabel={t("jobs.card.addSubmit")}
          cancelLabel={t("jobs.dialogCancel")}
          submitDisabled={adding.title.trim() === "" || adding.brief.trim() === ""}
          width="sm"
          testId={`${testId}-add-dialog`}
        >
          <Stack sx={{ gap: 2 }}>
            <TextInputField label={t("jobs.card.fields.title")} value={adding.title} onChange={(title) => setAdding({ ...adding, title })} dir="auto" testId={`${testId}-add-title`} />
            <TextInputField label={t("jobs.card.fields.brief")} value={adding.brief} onChange={(brief) => setAdding({ ...adding, brief })} multiline rows={6} dir="auto" testId={`${testId}-add-brief`} />
            <SelectField label={t("jobs.card.fields.role")} value={adding.role} onChange={(role) => setAdding({ ...adding, role: role as AgentRole })} options={roleOptions} testId={`${testId}-add-role`} />
          </Stack>
        </FormDialog>
      )}
    </Paper>
  );
}
