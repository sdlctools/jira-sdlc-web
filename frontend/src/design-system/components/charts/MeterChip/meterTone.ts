/** The bar's colour: under the warning, from it, from the high mark. */
export type MeterTone = "neutral" | "warning" | "error";

/** The tone a share (0–1) reads at: `error` from `highAt`, `warning` from `warnAt`, else `neutral`; `neutral` when
 * the share is unknown (null). */
export function meterTone(share: number | null, warnAt: number, highAt: number): MeterTone {
  if (share === null) return "neutral";
  if (share >= highAt) return "error";
  return share >= warnAt ? "warning" : "neutral";
}
