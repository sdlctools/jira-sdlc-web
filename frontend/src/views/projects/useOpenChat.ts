import { useCallback, useEffect, useRef, useState } from "react";

import type { PlaygroundChat } from "../../api/types";
import { getPlaygroundChat } from "../../api/workspace";

/** The chat on screen: one by its id, or a new one, which its first message will start. */
export type OpenChat = number | "new";

/**
 * **Which of a playground's chats is open** (backlog 930), read from the server: the latest at first, and from then on
 * the one the person is in. It is pinned: a turn in another chat (another tab, `jsw`) changes what is said about that
 * one, never which is open. `turns` is the open chat's alone: null until they are read, none for a new one. `visits`
 * counts the times the person went to a chat (`show`). `ready`: there is a worktree to talk in, else nothing is read.
 */
export function useOpenChat(instanceId: number, ready = true) {
  const [data, setData] = useState<PlaygroundChat | null>(null);
  const [error, setError] = useState<unknown>(undefined);
  const [open, setOpen] = useState<OpenChat | null>(null);
  // The chat a new one was started from, a press away until its first message goes.
  const [before, setBefore] = useState<number | null>(null);
  const [visits, setVisits] = useState(0);
  const pinned = useRef<OpenChat | null>(null);
  // Answers apply in the order they were asked: a slow one never undoes a newer.
  const order = useRef({ asked: 0, applied: 0 });

  const pin = (chat: OpenChat) => {
    pinned.current = chat;
    setOpen(chat);
  };
  const load = useCallback(() => {
    const n = ++order.current.asked;
    const chat = pinned.current;
    return getPlaygroundChat(instanceId, typeof chat === "number" ? chat : "latest").then(
      (answer) => {
        if (n < order.current.applied) return;
        order.current.applied = n;
        setData(answer);
        setError(undefined);
        if (pinned.current === null) pin(answer.chat ?? "new");
      },
      (cause: unknown) => { if (n > order.current.applied) setError(cause); },
    );
  }, [instanceId]);
  useEffect(() => { if (ready) void load(); }, [load, ready]);

  const show = (chat: OpenChat) => {
    setVisits((n) => n + 1);
    return go(chat);
  };
  const go = (chat: OpenChat) => {
    setBefore(chat === "new" && typeof pinned.current === "number" ? pinned.current : null);
    setError(undefined);
    pin(chat);
    return load();
  };
  /** A message sent from `from` is in `chat` (a new one's first is): follow it, unless the person has moved on since. */
  const sent = (from: OpenChat, chat: number) => (pinned.current === from ? go(chat) : load());

  return {
    data, error, open, before, visits, load, show, sent,
    turns: open === "new" ? [] : data !== null && data.chat === open ? data.turns : null,
  };
}

export type OpenChatRead = ReturnType<typeof useOpenChat>;

/** The address of a chat's place among the playground's tabs: the Chats tab, no subagent open. */
export const chatsView = (params: URLSearchParams) => {
  const q = new URLSearchParams(params);
  q.set("view", "chats");
  q.delete("agent");
  return q;
};
