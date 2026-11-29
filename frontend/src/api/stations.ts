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
  /** Its runs queued or running; null when unread. */
  live_runs: number | null;
};

export type Stations = {
  /** The hub first, then each station by name. */
  stations: Station[];
  kinds: { kind: StationKind; offered: boolean }[];
  version: { api: number; events: number };
};

export type NewStation = { name: string; kind: StationKind; url: string; code: string };

const post = (body: unknown): RequestInit => ({ method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

export const getStations = () => apiRequest<Stations>("/stations/");

/** Trade the station's start code at its `agent/exchange/`, keep the token's file, then check it. */
export const addStation = (fields: NewStation) => apiRequest<{ station: Station }>("/stations/", post(fields));

/** A new start code: its token file replaced, the row kept. */
export const repairStation = (id: number, code: string) =>
  apiRequest<{ station: Station }>(`/stations/${id}/repair/`, post({ code }));

export const checkStation = (id: number) => apiRequest<{ station: Station }>(`/stations/${id}/check/`, post({}));

/** Its row and its token file. */
export const removeStation = (id: number) => apiRequest<{ removed: number }>(`/stations/${id}/`, { method: "DELETE" });
