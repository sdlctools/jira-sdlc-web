import type { StationRun } from "../../api/types";

/** Whether a station's copied run waits on a card there (JSW-46): answered on that station, never here. */
export const stationWaiting = (run: Pick<StationRun, "status" | "waiting">) => run.status === "running" && run.waiting > 0;
