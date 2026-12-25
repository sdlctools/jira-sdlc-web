/**
 * **Every fallback poll's period, in one place** (JSW-67). A screen reads again on the tab's event stream
 * (`useEventRefresh`, JSW-42); it polls only while that stream is down and something it shows is going, at the period
 * named here. None of them polls while the tab is hidden.
 */

/** Something of an instance, an issue, a check, a setup action, a job or a resources read is going: the Instances tab,
 * an issue's view, Active, the Setup checklist and actions, a job's page, Resources while a read is awaited. */
export const LIVE_POLL_MS = 3000;

/** A live run's state and transcript (`useRun`): its lines are what the user watches. */
export const RUN_POLL_MS = 2500;

/** A playground's subagents while one works or a chat's turn may start one: Claude Code writes their files, which no
 * event tells of, so they are polled with the stream up too (`usePlaygroundAgents`). */
export const SUBAGENTS_POLL_MS = 3000;

/** A job's agents' runs (`useJobRuns`), and a backlog request whose plan is going. */
export const JOB_RUNS_POLL_MS = 5000;
export const REQUEST_POLL_MS = 5000;

/** Settings → Lead while an agent waits on staff, or a lead conversation is awaited. */
export const LEAD_POLL_MS = 5000;

/** A sign-in request's page while it waits (it ends in ten minutes, and its session's token follows the answer), and the
 * requests waiting, which every page shows a staff user. */
export const LOGIN_REQUEST_POLL_MS = 3000;
export const LOGIN_REQUESTS_POLL_MS = 15_000;

/** An issue's or a project's timeline while something of it is going. */
export const TIMELINE_POLL_MS = 10_000;

/** The sidebar's counts (ideas' open questions, jobs waiting): always shown, so always polled while the stream is down. */
export const NAV_COUNT_POLL_MS = 60_000;

/** How long Resources waits for each project's read it asked for (`instances.refreshed`) before it stops saying
 * "Checking…": a read that never reports doesn't hold the button. */
export const RESOURCES_WAIT_MS = 60_000;
