/**
 * Credential profiles (JSW-37, `backend/server/core/credential_profiles.py`): one file of credentials per organization,
 * `~/.config/jira-sdlc/profiles/<name>.env`, that projects name (`JST_CREDENTIALS`) instead of carrying their own
 * tokens. Staff only, reads too. A value is sent, never received: each key comes back as its state only.
 */
import { apiRequest } from "./client";
import type { SecretState } from "./setup";

/** The credential group: one source for all seven, never mixed per key (the plugin's `_jst_config.sh`). */
export const CREDENTIAL_KEYS = [
  "GITHUB_PAT_TOKEN",
  "JIRA_ASSIGNER_EMAIL",
  "JIRA_ASSIGNER_TOKEN",
  "JIRA_EXECUTOR_EMAIL",
  "JIRA_EXECUTOR_TOKEN",
  "JIRA_REVIEWER_EMAIL",
  "JIRA_REVIEWER_TOKEN",
] as const;
export type CredentialKey = (typeof CREDENTIAL_KEYS)[number];
export const OWNERS_KEY = "PROFILE_GITHUB_OWNERS";

export type CredentialProfile = {
  name: string;
  /** `~/.config/jira-sdlc/profiles/<name>.env`. */
  path: string;
  mode: string;
  /** Mode 0600: the plugin refuses a profile group or others can read. */
  private: boolean;
  owners: string[];
  keys: { key: CredentialKey; state: SecretState; secret: boolean }[];
  /** Every key set and owners named: what onboarding can offer. */
  complete: boolean;
  /** The machine default (`~/.config/jira-sdlc/default`). */
  default: boolean;
  /** The projects whose last check ran on it ("check"), or, unchecked, whose team file names it ("team-file"). */
  projects: { slug: string; name: string; seen: "check" | "team-file" }[];
  /** After a write: the projects whose checks were queued again. */
  checks_queued?: string[];
};

export type CredentialProfiles = {
  folder: string;
  default: string | null;
  profiles: CredentialProfile[];
  /** Why this app doesn't write the profiles ("" = it does): an instance (JSW-29). */
  read_only: string;
};

export type ProfileValues = Partial<Record<CredentialKey | typeof OWNERS_KEY, string>>;

const send = (method: "POST" | "PATCH", body: unknown): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export const getCredentialProfiles = () => apiRequest<CredentialProfiles>("/credential-profiles/");

export const createCredentialProfile = (name: string, values: ProfileValues) =>
  apiRequest<CredentialProfile>("/credential-profiles/", send("POST", { name, ...values }));

/** Replace the keys given (a token, the owners), keeping the others; the users' checks run again. */
export const updateCredentialProfile = (name: string, values: ProfileValues) =>
  apiRequest<CredentialProfile>(`/credential-profiles/${encodeURIComponent(name)}/`, send("PATCH", values));
