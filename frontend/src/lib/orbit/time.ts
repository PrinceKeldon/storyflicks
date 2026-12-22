// Orbit time helpers. Pure functions, shared by every Orbit skin.

/** Clock time: 726 -> "12:06", 25455 -> "7:04:15". */
export function formatClock(totalSeconds: number | null | undefined): string {
  const seconds = Math.max(0, Math.floor(totalSeconds ?? 0));
  const hours = Math.floor(seconds / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  const rest = seconds % 60;
  const mm = hours > 0 ? String(minutes).padStart(2, "0") : String(minutes);
  const ss = String(rest).padStart(2, "0");
  return hours > 0 ? `${hours}:${mm}:${ss}` : `${mm}:${ss}`;
}

/** ISO 8601 duration for Schema.org: 726 -> "PT12M6S", 25455 -> "PT7H4M15S". */
export function toIso8601Duration(totalSeconds: number | null | undefined): string {
  const seconds = Math.max(0, Math.floor(totalSeconds ?? 0));
  const hours = Math.floor(seconds / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  const rest = seconds % 60;
  let out = "PT";
  if (hours > 0) out += `${hours}H`;
  if (minutes > 0) out += `${minutes}M`;
  if (rest > 0 || (hours === 0 && minutes === 0)) out += `${rest}S`;
  return out;
}
