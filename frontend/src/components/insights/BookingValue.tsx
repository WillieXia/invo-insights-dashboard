import { useState } from "react";
import { Bar, BarChart, CartesianGrid, LabelList, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { poolWorth, rate, toShares } from "../../insights";
import type { CountBucket, SourceQuality, ValueStats } from "../../types";
import { CHART_MS } from "../../motion";
import { AXIS, GRID, InsightCard, count, money, pct } from "./InsightCard";

const BIN = 100;
const BINS = 11;

export function ValueDistribution({ bins, stats }: { bins: CountBucket[] | null; stats: ValueStats | null }) {
  const rows = toShares(
    Array.from({ length: BINS }, (_, k) => ({
      label: k === BINS - 1 ? `${money.format(k * BIN)}+` : `${money.format(k * BIN)}`,
      count: bins?.find((b) => b.key === k)?.count ?? 0,
    })),
  );
  return (
    <InsightCard
      title="Booking value distribution"
      question="Is the average booking hiding a spread of small and large ones?"
      takeaway={stats && stats.bookings ? `Median booking ${money.format(stats.median)}, average ${money.format(stats.mean)} across ${count.format(stats.bookings)} bookings.` : null}
      estimated
      loading={bins === null || stats === null}
      empty={!stats || stats.bookings === 0}
    >
      <ResponsiveContainer width="100%" height={230}>
        <BarChart data={rows} margin={{ top: 18, right: 12, bottom: 0, left: 0 }}>
          <CartesianGrid vertical={false} stroke={GRID} />
          <XAxis dataKey="label" tick={AXIS} axisLine={false} tickLine={false} interval={0} />
          <YAxis tickFormatter={(v: number) => `${Math.round(v * 100)}%`} tick={AXIS} axisLine={false} tickLine={false} width={44} />
          <Tooltip formatter={(v, _n, item) => [`${pct(Number(v), 1)} (${count.format(Number(item?.payload?.count ?? 0))} bookings)`, "Share"]} labelFormatter={(l) => `From ${l}`} />
          <Bar dataKey="share" fill="#0d9488" radius={[6, 6, 0, 0]} animationDuration={CHART_MS} animationEasing="ease-out">
            <LabelList dataKey="share" position="top" formatter={(v) => (Number(v) >= 0.01 ? pct(Number(v)) : "")} fontSize={10} fill="#0f3d3a" />
          </Bar>
        </BarChart>
      </ResponsiveContainer>
      <p className="insight-legend">Each bar is the share of all bookings in a $100 band; the bars add up to 100%.</p>
    </InsightCard>
  );
}

const ASSUMPTIONS = [0.1, 0.25, 0.5];

export function QualifiedPool({ sources }: { sources: SourceQuality[] | null }) {
  const [share, setShare] = useState(0.25);
  const rows = (sources ?? [])
    .map((s) => ({ ...s, open_leads: s.open_leads ?? 0, value: rate(s.revenue, s.booked) ?? 0 }))
    .filter((s) => s.open_leads > 0)
    .sort((a, b) => b.open_leads - a.open_leads);
  const { pool, worth } = poolWorth(sources ?? [], share);
  const max = Math.max(1, ...rows.map((r) => r.open_leads));
  return (
    <InsightCard
      title="Qualified, not booked"
      question="Where is the unbooked opportunity, and what could it be worth?"
      takeaway={
        pool
          ? `${count.format(pool)} qualified callers have not booked since their qualified call. If ${pct(share)} of them booked at their source's average booking, that is about ${money.format(worth)}.`
          : null
      }
      journey
      loading={sources === null}
      empty={rows.length === 0}
      actions={
        <div className="segmented" role="group" aria-label="Share of qualified callers who would book">
          {ASSUMPTIONS.map((a) => (
            <button key={a} type="button" aria-pressed={share === a} onClick={() => setShare(a)}>
              {pct(a)} book
            </button>
          ))}
        </div>
      }
    >
      <ul className="stage-bars">
        {rows.slice(0, 10).map((r) => (
          <li key={r.source_id}>
            <span className="stage-label">{r.source}</span>
            <span className="stage-track">
              <span style={{ width: `${(r.open_leads / max) * 100}%`, background: "#0ea5e9" }} />
            </span>
            <span className="stage-value">
              {count.format(r.open_leads)} <em>{r.value ? money.format(r.open_leads * share * r.value) : "no bookings yet"}</em>
            </span>
          </li>
        ))}
      </ul>
    </InsightCard>
  );
}
