import type { Granularity } from "./types";

const SHORT_DAY = new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric", timeZone: "UTC" });
const LONG_DAY = new Intl.DateTimeFormat("en-US", {
  weekday: "short",
  month: "short",
  day: "numeric",
  year: "numeric",
  timeZone: "UTC",
});
const HOUR = new Intl.DateTimeFormat("en-US", { hour: "numeric", timeZone: "UTC" });

export function formatBucket(iso: string, granularity: Granularity, withYear = false): string {
  const d = new Date(iso);
  const day = (withYear ? LONG_DAY : SHORT_DAY).format(d);
  if (granularity === "day") return day;
  const hour = HOUR.format(d);
  return withYear ? `${day}, ${hour}` : `${day} ${hour}`;
}
