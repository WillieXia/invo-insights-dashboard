import { MIN_SLOT_CALLS, WEEKDAYS, formatHour, rate, smoothedRate, weakestSlot } from "../../insights";
import type { HeatCell } from "../../types";
import { useState } from "react";
import { InsightCard, count, pct } from "./InsightCard";

const MIN_CALLS = MIN_SLOT_CALLS;

function tone(value: number, average: number): string {
  const gap = value - average;
  if (gap <= -0.15) return "heat-bad";
  if (gap <= -0.05) return "heat-warn";
  if (gap >= 0.05) return "heat-good";
  return "heat-ok";
}

export function AnswerHeatmap({ cells }: { cells: HeatCell[] | null }) {
  const rows = cells ?? [];
  const calls = rows.reduce((a, c) => a + c.calls, 0);
  const answered = rows.reduce((a, c) => a + c.answered, 0);
  const average = rate(answered, calls) ?? 0;
  const shown = rows.filter((c) => c.calls >= MIN_CALLS);
  const first = shown.length ? Math.min(...shown.map((c) => c.hour)) : 0;
  const last = shown.length ? Math.max(...shown.map((c) => c.hour)) : -1;
  const hours = Array.from({ length: Math.max(last - first + 1, 0) }, (_, i) => first + i);
  const byKey = new Map(rows.map((c) => [`${c.weekday}-${c.hour}`, c]));
  const worst = weakestSlot(rows);
  const [cross, setCross] = useState<{ weekday: number; hour: number } | null>(null);
  return (
    <InsightCard
      title="Answer rate by hour and weekday"
      question="When does the clinic miss calls? (office local time)"
      takeaway={
        worst
          ? `Lowest: ${WEEKDAYS[worst.weekday - 1]} ${formatHour(worst.hour)}, ${pct(worst.answered / worst.calls)} answered of ${count.format(worst.calls)} calls (overall ${pct(average)}).`
          : null
      }
      loading={cells === null}
      empty={rows.length === 0}
      wide
    >
      <div
        className={`heatmap${cross ? " is-crossing" : ""}`}
        style={{ gridTemplateColumns: `44px repeat(${hours.length}, minmax(0, 1fr))` }}
        onPointerLeave={() => setCross(null)}
      >
        <span />
        {hours.map((h) => (
          <span key={h} className="heat-col">
            {h % 2 === 0 ? formatHour(h) : ""}
          </span>
        ))}
        {WEEKDAYS.map((day, i) => (
          <HeatRow
            key={day}
            day={day}
            weekday={i + 1}
            hours={hours}
            byKey={byKey}
            average={average}
            cross={cross}
            onCross={setCross}
          />
        ))}
      </div>
      <p className="insight-legend">
        <span className="heat-key heat-bad" /> well below average <span className="heat-key heat-warn" /> below{" "}
        <span className="heat-key heat-ok" /> about average <span className="heat-key heat-good" /> above · blank = fewer than{" "}
        {MIN_CALLS} calls. Slots with few calls are pulled toward the overall rate, so a handful of calls cannot make a slot look
        great or terrible; hover for the raw numbers.
      </p>
    </InsightCard>
  );
}

interface RowProps {
  day: string;
  weekday: number;
  hours: number[];
  byKey: Map<string, HeatCell>;
  average: number;
  cross: { weekday: number; hour: number } | null;
  onCross: (slot: { weekday: number; hour: number } | null) => void;
}

function HeatRow({ day, weekday, hours, byKey, average, cross, onCross }: RowProps) {
  return (
    <>
      <span className={`heat-row${cross?.weekday === weekday ? " is-cross" : ""}`}>{day}</span>
      {hours.map((h, i) => {
        const cell = byKey.get(`${weekday}-${h}`);
        const lit = cross !== null && (cross.weekday === weekday || cross.hour === h);
        const style = { ["--d" as string]: weekday + i };
        if (!cell || cell.calls < MIN_CALLS)
          return <span key={h} className={`heat-cell heat-empty${lit ? " is-cross" : ""}`} style={style} onPointerEnter={() => onCross({ weekday, hour: h })} />;
        const value = cell.answered / cell.calls;
        const score = smoothedRate(cell, average);
        return (
          <span
            key={h}
            className={`heat-cell ${tone(score, average)}${lit ? " is-cross" : ""}${cross?.weekday === weekday && cross.hour === h ? " is-focus" : ""}`}
            style={style}
            onPointerEnter={() => onCross({ weekday, hour: h })}
            title={`${day} ${formatHour(h)}: ${pct(value)} answered (${count.format(cell.answered)} of ${count.format(cell.calls)} calls)`}
          />
        );
      })}
    </>
  );
}
