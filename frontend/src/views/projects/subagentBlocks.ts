import { useState } from "react";

import type { SubagentCaller } from "../../api/types";

/** Where the blocks a reader opened or closed are kept: `{"<playground>/<caller>": open}`. */
export const BLOCKS_STORAGE_KEY = "jsw.subagentBlocks";
/** The oldest choices go first: a playground's life is days, the browser's is years. */
const KEPT_MAX = 200;

const keyOf = (instanceId: number, caller: SubagentCaller) => `${instanceId}/${caller.kind}-${caller.id}`;

const readKept = (): Record<string, boolean> => {
  try {
    const parsed: unknown = JSON.parse(localStorage.getItem(BLOCKS_STORAGE_KEY) ?? "{}");
    return typeof parsed === "object" && parsed !== null && !Array.isArray(parsed) ? (parsed as Record<string, boolean>) : {};
  } catch {
    return {};
  }
};

const keep = (key: string, open: boolean): void => {
  const { [key]: _before, ...others } = readKept();
  try {
    localStorage.setItem(BLOCKS_STORAGE_KEY, JSON.stringify(Object.fromEntries([...Object.entries(others), [key, open]].slice(-KEPT_MAX))));
  } catch {
    // Private mode or a full quota: the choice still holds for this visit.
  }
};

export const workingIn = (caller: SubagentCaller) => caller.batches.flatMap((b) => b.agents).filter((a) => a.state === "working").length;

/**
 * **Which callers' blocks are open.** Each is settled once, when the tab first shows it: as the reader left it in this
 * browser, else open for the newest (the first of `callers`) and for one with a subagent at work; `reveals` opens the one
 * that holds what the reader came for. From then on only the reader moves it, never an update of the page.
 */
export function useSubagentBlocks(instanceId: number, callers: readonly SubagentCaller[], reveals: (caller: SubagentCaller) => boolean) {
  const [settled, setSettled] = useState<Record<string, boolean>>({});
  const fresh = callers.filter((caller) => !(keyOf(instanceId, caller) in settled));
  // Adjusted during render, so a block never paints the other way first.
  if (fresh.length > 0) {
    const kept = readKept();
    setSettled({
      ...settled,
      ...Object.fromEntries(fresh.map((caller) => {
        const key = keyOf(instanceId, caller);
        return [key, reveals(caller) || (kept[key] ?? (caller === callers[0] || workingIn(caller) > 0))];
      })),
    });
  }
  return {
    isOpen: (caller: SubagentCaller) => settled[keyOf(instanceId, caller)] ?? false,
    toggle: (caller: SubagentCaller) => {
      const key = keyOf(instanceId, caller);
      const open = !(settled[key] ?? false);
      setSettled({ ...settled, [key]: open });
      keep(key, open);
    },
  };
}
