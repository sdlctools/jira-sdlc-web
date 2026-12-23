/**
 * The hub's stations (JSW-45, `backend/server/core/stations.py`, `core/station_views.py`): Settings → Stations. A
 * station is an entry point URL and a token; the hub trades the station's start code for that token and keeps it in a
 * file of its own, never in an answer: nothing here carries it. The list is a read; adding, re-pairing and removing
 * are staff only; a check is staff's or an agent's with `sync`.
 */
import { apiRequest } from "./client";

export type StationKind = "pc" | "cluster" | "service";
/** `ok`, `down` (no answer), `refused` (a 401: its token), `""` not checked yet. */
export type StationHealth = "ok" | "down" | "refused" | "";
/** `none`: the hub's own row; `missing`: no token file on the hub; `unknown`: no expiry read yet. */
export type StationTokenState = "live" | "expires_soon" | "expired" | "missing" | "unknown" | "none";

/** Ready, or the first reason it isn't (`core.stations.readiness`): it doesn't answer, its token, another `api` or
 * `events` than this hub's (other commits alone are still ready: `repos`), its Dagster not running, its last `./stack update` failed; `unchecked`: not read (lately). */
export type StationReadyState = "ready" | "off" | "unpaired" | "version" | "dagster" | "update" | "unchecked";
/** One repo of a station against this hub's: `unknown`, a commit this hub's clone doesn't have. */
export type StationRepo = {
  repo: string;
  /** Short. */
  commit: string;
  branch: string;
  state: "same" | "behind" | "ahead" | "diverged" | "unknown";
  behind: number | null;
  ahead: number | null;
};
/** How its last `./stack update` ended: by hand, or as the PC started. */
export type StationUpdate = { at: string; ok: boolean; kind: string; reason: string; by: string };

export type Station = {
  /** null for the hub itself. */
  id: number | null;
  name: string;
  kind: StationKind;
  /** Its entry point: the API's origin. */
  url: string;
  hub: boolean;
  added_by: string;
  created: string | null;
  paired_at: string | null;
  /** The station's session the hub reads with: `station-1 for admin`. */
  session: string;
  token_expires_at: string | null;
  token_state: StationTokenState;
  checked_at: string | null;
  last_seen_at: string | null;
  health: StationHealth;
  api_version: number | null;
  events_version: number | null;
  /** Why its last check didn't read it: a version mismatch, a 401, no answer. `""` when it did. */
  refusal: string;
  /** Null for the hub: it is what the others are compared with. */
  ready: { state: StationReadyState; detail: string } | null;
  /** [] when its version doesn't say. */
  repos: StationRepo[];
  /** Null: none recorded. */
  update: StationUpdate | null;
  /** When this hub last traded its token for a new one, and why the last try failed (`""`: it didn't). */
  renewed_at: string | null;
  renew_error: string;
  /** Its runs queued or running; null when unread. */
  live_runs: number | null;
  /** N1 (JSW-46): its UI as this hub's browser reaches it (`""`: none; a copied run links there), the last event of its
   * outbox copied here (null for the hub), its last pull answer, why the last pull got none, why its pull stopped (a
   * token, a version mismatch: it doesn't retry until a re-pair or a clean check), and whether its copies may be behind
   * (`stale`: stopped, or no answer for `stale_after_s`). */
  web_url: string;
  cursor: number | null;
  pulled_at: string | null;
  pull_error: string;
  pull_stopped: string;
  stale: boolean;
  stale_after_s: number;
};

export type Stations = {
  /** The hub first, then each station by name. */
  stations: Station[];
  kinds: { kind: StationKind; offered: boolean }[];
  version: { api: number; events: number };
};

export type NewStation = { name: string; kind: StationKind; url: string; code: string; web_url?: string };

const post = (body: unknown): RequestInit => ({ method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

export const getStations = () => apiRequest<Stations>("/stations/");

/** Trade the station's start code at its `agent/exchange/`, keep the token's file, then check it. */
export const addStation = (fields: NewStation) => apiRequest<{ station: Station }>("/stations/", post(fields));

/** A new start code: its token file replaced, the row kept. */
export const repairStation = (id: number, code: string) =>
  apiRequest<{ station: Station }>(`/stations/${id}/repair/`, post({ code }));

export const checkStation = (id: number) => apiRequest<{ station: Station }>(`/stations/${id}/check/`, post({}));

/** Its web address (JSW-46): where a copied run's link opens; `""` for none. */
export const setStationWebUrl = (id: number, webUrl: string) =>
  apiRequest<{ station: Station }>(`/stations/${id}/`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ web_url: webUrl }) });

/** Its row, its token file and its copies. */
export const removeStation = (id: number) => apiRequest<{ removed: number }>(`/stations/${id}/`, { method: "DELETE" });
