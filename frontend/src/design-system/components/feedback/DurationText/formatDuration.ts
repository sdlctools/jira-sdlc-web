/**
 * **An elapsed time in words** — two units at most: `"0s"`, `"45s"`,
 * `"4m 12s"`, `"1h 03m"`, `"2d 4h"`. Under a second and negative are `"0s"`;
 * seconds are dropped from an hour up, and minutes are zero-padded after
 * hours. Pure, so a test can hold it to a table.
 */
export function formatDuration(ms: number): string {
  if (!Number.isFinite(ms) || ms < 1000) return "0s";
  const totalSeconds = Math.floor(ms / 1000);
  const days = Math.floor(totalSeconds / 86400);
  const hours = Math.floor((totalSeconds % 86400) / 3600);
  const minutes = Math.floor((totalSeconds % 3600) / 60);
  const seconds = totalSeconds % 60;
  if (days > 0) return hours > 0 ? `${days}d ${hours}h` : `${days}d`;
  if (hours > 0) return `${hours}h ${String(minutes).padStart(2, "0")}m`;
  if (minutes > 0) return `${minutes}m ${seconds}s`;
  return `${seconds}s`;
}
