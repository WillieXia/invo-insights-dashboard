import { WEEKDAYS, formatHour, poolWorth, rate, weakestSlot } from "../../insights";
import type { Insights } from "../../types";
import { count, money, pct } from "./InsightCard";
import { LoadingIndicator, busyClass, useBusy } from "../Loading";
import { AnimatedNumber } from "../../motion";

const SHARE = 0.25;

function minutes(seconds: number): string {
  return seconds < 90 ? `${Math.round(seconds)}s` : `${(seconds / 60).toFixed(1)} min`;
}

interface Tile {
  label: string;
  value: string;
  note: string;
  href: string;
  tone: string;
}

function tiles(data: Insights): Tile[] {
  const out: Tile[] = [];
  const booked = data.duration.find((d) => d.outcome === "booked");
  const missed = data.duration.find((d) => d.outcome === "missed");
  if (booked) {
    out.push({
      label: "Typical booked call",
      value: `${data.estimated ? "≈ " : ""}${minutes(booked.p50)}`,
      note: missed ? `Missed calls last ${minutes(missed.p50)}` : `Middle half ${minutes(booked.p25)} to ${minutes(booked.p75)}`,
      href: "#call-length",
      tone: "#10b981",
    });
  }
  const calls = data.heatmap.reduce((a, c) => a + c.calls, 0);
  const answered = data.heatmap.reduce((a, c) => a + c.answered, 0);
  const overall = rate(answered, calls);
  if (overall !== null) {
    const weak = weakestSlot(data.heatmap);
    out.push({
      label: "Answer rate",
      value: pct(overall),
      note: weak ? `Weakest: ${WEEKDAYS[weak.weekday - 1]} ${formatHour(weak.hour)} (${pct(weak.answered / weak.calls)})` : "Across all hours",
      href: "#when",
      tone: "#f59e0b",
    });
  }
  if (data.missed && data.missed.total > 0) {
    out.push({
      label: "Missed callers who call back",
      value: pct(rate(data.missed.callback_7d, data.missed.total)),
      note: `${pct(rate(data.missed.booked_7d, data.missed.total))} book within 7 days`,
      href: "#callers",
      tone: "#0ea5e9",
    });
  }
  const { pool, worth } = poolWorth(data.sources, SHARE);
  if (pool > 0) {
    out.push({
      label: "Qualified, not booked",
      value: count.format(pool),
      note: `About ${money.format(worth)} if ${pct(SHARE)} booked`,
      href: "#value",
      tone: "#6366f1",
    });
  }
  return out;
}

export function KeyFindings({ data }: { data: Insights | null }) {
  const items = data ? tiles(data) : [];
  const busy = useBusy();
  return (
    <section className={busyClass("key-findings", busy)} aria-label="Key findings">
      <LoadingIndicator busy={busy} />
      {data === null
        ? Array.from({ length: 4 }, (_, i) => <div key={i} className="skeleton finding-skeleton" />)
        : items.map((t, i) => (
            <a key={t.label} className="finding" href={t.href} style={{ ["--finding-accent" as string]: t.tone, ["--i" as string]: i }}>
              <span className="finding-label">{t.label}</span>
              <strong className="finding-value">
                <AnimatedNumber text={t.value} />
              </strong>
              <span className="finding-note">{t.note}</span>
            </a>
          ))}
    </section>
  );
}
