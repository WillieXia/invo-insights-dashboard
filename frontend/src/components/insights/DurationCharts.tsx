import { useState } from "react";
import { Bar, BarChart, CartesianGrid, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { BAND_LABELS, rate } from "../../insights";
import { OUTCOMES, OUTCOME_COLORS, OUTCOME_LABELS } from "../../types";
import type { DurationBand, DurationSpread } from "../../types";
import { CHART_MS } from "../../motion";
import { AXIS, GRID, InsightCard, count, pct } from "./InsightCard";

const WIDTH = 560;
const HEIGHT = 250;
const PAD = { top: 14, right: 12, bottom: 34, left: 46 };

function minutes(seconds: number): string {
  return seconds < 90 ? `${Math.round(seconds)}s` : `${(seconds / 60).toFixed(1)}m`;
}

export function DurationByOutcome({ data }: { data: DurationSpread[] | null }) {
  const [hover, setHover] = useState<string | null>(null);
  const rows = data ? OUTCOMES.flatMap((o) => data.filter((d) => d.outcome === o)) : [];
  const max = Math.max(60, ...rows.map((r) => r.p90));
  const top = Math.ceil(max / 60) * 60;
  const y = (v: number) => HEIGHT - PAD.bottom - ((HEIGHT - PAD.top - PAD.bottom) * v) / top;
  const slot = (WIDTH - PAD.left - PAD.right) / Math.max(rows.length, 1);
  const ticks = Array.from({ length: 5 }, (_, i) => (top * i) / 4);
  const hoveredIndex = rows.findIndex((r) => r.outcome === hover);
  const hovered = hoveredIndex >= 0 ? rows[hoveredIndex] : null;
  const hoveredX = PAD.left + slot * hoveredIndex + slot / 2;
  const booked = rows.find((r) => r.outcome === "booked");
  const missed = rows.find((r) => r.outcome === "missed");
  const takeaway =
    booked && missed
      ? `Booked calls typically run ${minutes(booked.p50)} (middle half ${minutes(booked.p25)} to ${minutes(booked.p75)}); missed calls last ${minutes(missed.p50)}.`
      : null;
  return (
    <InsightCard
      title="Call duration by outcome"
      question="Does call length influence the outcome?"
      takeaway={takeaway}
      estimated
      loading={data === null}
      empty={rows.length === 0}
    >
      <div className="insight-svg-wrap">
      <svg viewBox={`0 0 ${WIDTH} ${HEIGHT}`} className="insight-svg" role="img" aria-label="Call duration spread by outcome">
        {ticks.map((t) => (
          <g key={t}>
            <line x1={PAD.left} x2={WIDTH - PAD.right} y1={y(t)} y2={y(t)} stroke={GRID} />
            <text x={PAD.left - 6} y={y(t) + 4} textAnchor="end" fontSize="11" fill="#5f7f7a">
              {minutes(t)}
            </text>
          </g>
        ))}
        {rows.map((r, i) => {
          const x = PAD.left + slot * i + slot / 2;
          const color = OUTCOME_COLORS[r.outcome];
          return (
            <g key={r.outcome}>
              <line x1={x} x2={x} y1={y(r.p90)} y2={y(r.p10)} stroke={color} strokeWidth="2" />
              <rect x={x - 18} y={y(r.p75)} width="36" height={Math.max(y(r.p25) - y(r.p75), 1)} rx="4" fill={color} fillOpacity="0.35" stroke={color} />
              <line x1={x - 18} x2={x + 18} y1={y(r.p50)} y2={y(r.p50)} stroke="#0f3d3a" strokeWidth="2.5" />
              <circle cx={x} cy={y(r.mean)} r="3.5" fill="#fff" stroke="#0f3d3a" strokeWidth="1.5" />
              <rect
                role="button"
                tabIndex={0}
                aria-label={`${OUTCOME_LABELS[r.outcome]}: ${count.format(r.calls)} calls`}
                x={x - slot / 2}
                y={0}
                width={slot}
                height={HEIGHT}
                fill={hover === r.outcome ? "#0d9488" : "transparent"}
                fillOpacity={0.07}
                onMouseEnter={() => setHover(r.outcome)}
                onMouseLeave={() => setHover(null)}
                onFocus={() => setHover(r.outcome)}
                onBlur={() => setHover(null)}
              />
              <text x={x} y={HEIGHT - 16} textAnchor="middle" fontSize="11" fill="#5f7f7a">
                {OUTCOME_LABELS[r.outcome]}
              </text>
              <text x={x} y={HEIGHT - 4} textAnchor="middle" fontSize="10" fill="#8aa6a1">
                {count.format(r.calls)}
              </text>
            </g>
          );
        })}
      </svg>
      {hovered && (
        <div className="insight-tip insight-tip-float" style={{ left: `${Math.min(Math.max((hoveredX / WIDTH) * 100, 14), 86)}%` }}>
          <strong>{OUTCOME_LABELS[hovered.outcome]}</strong>
          <div>{count.format(hovered.calls)} calls</div>
          <div>Median {minutes(hovered.p50)}</div>
          <div>Middle half {minutes(hovered.p25)} to {minutes(hovered.p75)}</div>
          <div>10th to 90th percentile {minutes(hovered.p10)} to {minutes(hovered.p90)}</div>
          <div>Average {minutes(hovered.mean)}</div>
        </div>
      )}
      </div>
      <p className="insight-legend">Box = middle half of calls · line = median · dot = average · whiskers = 10th to 90th percentile</p>
    </InsightCard>
  );
}

export function BookingRateByLength({ bands }: { bands: DurationBand[] | null }) {
  const rows = (bands ?? []).map((b) => ({ ...b, label: BAND_LABELS[b.band], rate: rate(b.booked, b.calls) }));
  const best = rows.filter((r) => r.calls >= 50 && r.rate !== null).sort((a, b) => (b.rate ?? 0) - (a.rate ?? 0))[0];
  return (
    <InsightCard
      title="Booking rate by call length"
      question="Is there a call-length sweet spot? (answered calls only)"
      takeaway={best ? `Answered calls of ${best.label} book most often: ${pct(best.rate, 1)} of ${count.format(best.calls)} calls.` : null}
      loading={bands === null}
      empty={rows.every((r) => r.calls === 0)}
    >
      <ResponsiveContainer width="100%" height={250}>
        <BarChart data={rows} margin={{ top: 18, right: 12, bottom: 0, left: 0 }}>
          <CartesianGrid vertical={false} stroke={GRID} />
          <XAxis dataKey="label" tick={AXIS} axisLine={false} tickLine={false} />
          <YAxis tickFormatter={(v: number) => `${Math.round(v * 100)}%`} tick={AXIS} axisLine={false} tickLine={false} width={44} />
          <Tooltip
            formatter={(value, _name, item) => {
              const row = item?.payload as { booked: number; calls: number };
              return [`${pct(Number(value), 1)} (${count.format(row.booked)} booked of ${count.format(row.calls)} answered calls)`, "Booking rate"];
            }}
            labelFormatter={(label) => `Call length ${label}`}
          />
          <Bar dataKey="rate" radius={[6, 6, 0, 0]} animationDuration={CHART_MS} animationEasing="ease-out">
            {rows.map((r) => (
              <Cell key={r.band} fill={best && r.band === best.band ? "#0d9488" : "#99d5cf"} />
            ))}
          </Bar>
        </BarChart>
      </ResponsiveContainer>
      <p className="insight-legend">
        Each bar is that length's own booking rate (booked ÷ answered calls in the band), so the bars are not shares of a whole and do not add up to 100%. The highlight needs at least 50 calls.
      </p>
    </InsightCard>
  );
}
