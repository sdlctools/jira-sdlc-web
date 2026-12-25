/**
 * Jobs version 2 (`backend/server/core/machine_job_views.py`): a job driven by a state machine. No page yet: they are
 * started and answered with `jsw machine`, and the Waiting list shows the ones whose card waits for the user.
 */
import { apiRequest } from "./client";

export type MachineCard = { id: number; at: string; title: string; answers: string[]; takes_data: boolean };
export type MachineJob = {
  id: number;
  project: string;
  project_name: string;
  machine: string;
  /** What it is about: the first text of its input. */
  topic: string;
  status: "running" | "stuck" | "ended";
  at: string;
  error: string;
  by: string;
  created: string;
  finished: string | null;
  steps_taken: number;
  card: MachineCard | null;
};

/** Every project's jobs with a card to answer, newest first. */
export const listWaitingMachineJobs = () => apiRequest<{ jobs: MachineJob[] }>("/machine-jobs/?waiting=1");
