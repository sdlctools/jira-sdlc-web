import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Chip from "@mui/material/Chip";
import Typography from "@mui/material/Typography";
import ChatRoundedIcon from "@mui/icons-material/ChatRounded";
import PlayCircleOutlineRoundedIcon from "@mui/icons-material/PlayCircleOutlineRounded";

import type { SetupRun } from "../../api/setup";
import type { ChatTurn } from "../../api/types";
import { InlineAlert } from "../../design-system/components/feedback";
import { EmptyState, LoadingLine } from "../../design-system/components/states";
import RunRows from "../shared/RunRows";
import ConvertPanel from "./ConvertPanel";
import { TurnPictures } from "./ChatPictures";
import SkillRunPanel from "./SkillRunPanel";
import TurnWords from "./TurnWords";
import { isTurn, usePlaygroundRuns } from "./usePlaygroundRuns";

type Props = {
  slug: string;
  instanceId: number;
  /** To a turn's chat, where it is answered, stopped and gone on with. */
  onOpenChat: (chat: number) => void;
  headingLevel: 2 | 3 | 4;
  testId: string;
};

/**
 * **A playground's runs** (backlog 454): every turn of its chats and every Convert to issue, the newest first, as the
 * rows an issue's executor and reviewer runs are (`RunRows`, `SkillRunPanel`): each its state, model, time, turns,
 * tokens and cost, and opened, its whole log. They are read here: a turn is acted on in its chat, a conversion on the
 * Convert tab.
 */
export default function PlaygroundRuns({ slug, instanceId, onOpenChat, headingLevel, testId }: Props) {
  const { t } = useTranslation();
  const { runs, older, failed } = usePlaygroundRuns(slug, instanceId);
  if (failed) return <InlineAlert severity="error" testId={`${testId}-error`}>{t("playgrounds.runs.loadError")}</InlineAlert>;
  if (runs === undefined) return <LoadingLine testId={`${testId}-loading`}>{t("playgrounds.runs.loading")}</LoadingLine>;
  if (runs.length === 0) return <EmptyState icon={<PlayCircleOutlineRoundedIcon />} testId={`${testId}-empty`}>{t("playgrounds.runs.empty")}</EmptyState>;
  return (
    <Box data-testid={testId} sx={{ minWidth: 0 }}>
      <RunRows
        runs={runs}
        testId={testId}
        headingLevel={headingLevel}
        meta={(run, id) => <Chip size="small" variant="outlined" label={t(isTurn(run) ? "playgrounds.runs.turn" : "playgrounds.runs.convert")} data-testid={`${id}-kind`} />}
        render={(run, _own, id) => isTurn(run) ? (
          <TurnRun key={run.id} slug={slug} turn={run} onOpenChat={() => onOpenChat(run.chat)} testId={id} />
        ) : (
          <ConvertPanel key={run.id} slug={slug} instanceId={instanceId} initial={run} staff={false} readOnly heading={false} onChanged={() => undefined} testId={id} />
        )}
      />
      {older > 0 && <Typography variant="caption" component="p" sx={{ color: "text.secondary", mt: 1 }} data-testid={`${testId}-older`}>{t("playgrounds.chat.older", { count: older })}</Typography>}
    </Box>
  );
}

const never = () => Promise.reject<SetupRun>(new Error("a turn is sent from its chat"));

/** A turn, opened: the way to its chat, then the run as every skill's is, its message as the chat shows it. */
function TurnRun({ slug, turn, onOpenChat, testId }: { slug: string; turn: ChatTurn; onOpenChat: () => void; testId: string }) {
  const { t } = useTranslation();
  const words = t("playgrounds.runs.turn");
  return (
    <>
      <Button size="small" startIcon={<ChatRoundedIcon />} onClick={onOpenChat} sx={{ mb: 0.5, marginInlineStart: -0.75 }} data-testid={`${testId}-open-chat`}>{t("playgrounds.runs.openChat")}</Button>
      <SkillRunPanel
        slug={slug}
        initial={turn}
        source={{ start: never }}
        texts={{
          title: words, intro: "", none: "", run: "", confirmTitle: "", confirm: "", confirmButton: "", inputLabel: words, inputHelp: "", inputRequired: false,
          noteShown: (note) => note, cancelConfirm: "", revise: "", reviseTitle: "", reviseIntro: "", reviseButton: "", changesLabel: words,
        }}
        role="executor"
        staff={false}
        readOnly
        heading={false}
        startable={false}
        renderNote={(note, id) => <TurnWords message={note} testId={id} />}
        result={() => <TurnPictures files={turn.files ?? []} testId={`${testId}-pictures`} />}
        onChanged={() => undefined}
        testId={testId}
      />
    </>
  );
}
