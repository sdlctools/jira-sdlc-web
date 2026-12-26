/**
 * **The app's database is down** (the API's 503, `reason: "database_down"`: backend/server/core/database_down.py): one state
 * for the tab, which the shell says above every screen (`views/main/DatabaseDownBanner.tsx`). While it lasts the app is
 * asked every `ASK_MS` whether the database is back; every read waits for that (`client.ts`), so a screen neither shows an
 * error nor loses what is typed in it, and goes on by itself.
 */
export const DATABASE_DOWN = "database_down";
export const ASK_MS = 3000;

/** `start`: the command that brings it back, "" when the app doesn't say (it is on another computer). */
export type DatabaseDown = { start: string };

let current: DatabaseDown | null = null;
let back: Promise<void> = Promise.resolve();
let timer: ReturnType<typeof setTimeout> | undefined;
const listeners = new Set<() => void>();

const say = (next: DatabaseDown | null) => {
  current = next;
  for (const listener of [...listeners]) listener();
};

/** Down now, or null. */
export const databaseDown = () => current;
/** Resolves once it is back; at once while it is up. */
export const databaseBack = () => back;
export const onDatabaseDown = (listener: () => void) => {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
};

/** The app said its database is down; `answers` asks it again. */
export function databaseIsDown(said: DatabaseDown, answers: () => Promise<boolean>) {
  if (current !== null) return;
  back = new Promise((resolve) => {
    const ask = () => {
      timer = setTimeout(async () => {
        if (!(await answers())) return ask();
        say(null);
        resolve();
      }, ASK_MS);
    };
    ask();
  });
  say(said);
}

/** Tests: up, nobody asking. */
export function resetDatabaseDown() {
  clearTimeout(timer);
  back = Promise.resolve();
  say(null);
}
