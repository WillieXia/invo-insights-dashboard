import type { Granularity } from "./types";

export function formatBucket(iso: string, granularity: Granularity, withYear = false): string {
  const d = new Date(iso);
  const day = d.toLocaleDateString("en-US", {
    ...(withYear ? { weekday: "short" } : {}),
    month: "short",
    day: "numeric",
    ...(withYear ? { year: "numeric" } : {}),
    timeZone: "UTC",
  });
  if (granularity === "day") return day;
  const hour = d.toLocaleTimeString("en-US", { hour: "numeric", timeZone: "UTC" });
  return withYear ? `${day}, ${hour}` : `${day} ${hour}`;
}
