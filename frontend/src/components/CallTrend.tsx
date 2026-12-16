import { useState } from "react";
import {
  Bar,
  CartesianGrid,
  ComposedChart,
  Legend,
  Line,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { formatBucket } from "../format";
import { OUTCOMES, OUTCOME_COLORS, OUTCOME_LABELS } from "../types";
import type { Granularity, VolumePoint } from "../types";

interface Props {
  data: VolumePoint[] | null;
  granularity: Granularity;
  realStart: string | null;
}

type SeriesKey = "calls" | (typeof OUTCOMES)[number];

const ORDER: SeriesKey[] = ["calls", ...OUTCOMES];
const NAMES: Record<SeriesKey, string> = { calls: "Calls", ...OUTCOME_LABELS };
const COLORS: Record<SeriesKey, string> = { calls: "#ccefe9", ...OUTCOME_COLORS, unknown: "#64748b" };

const BUCKET_MS: Record<Granularity, number> = { hour: 3_600_000, day: 86_400_000 };
const count = new Intl.NumberFormat("en-US");
const pct = (v: number) => `${(v * 100).toFixed(1)}%`;

function boundaryBucket(data: VolumePoint[], granularity: Granularity, realStart: string | null): string | null {
  if (!realStart) return null;
  const at = Date.parse(realStart);
  const hit = data.find((p) => {
    const start = Date.parse(p.bucket);
    return start <= at && at < start + BUCKET_MS[granularity];
  });
  return hit && hit.bucket !== data[0].bucket ? hit.bucket : null;
}

export function CallTrend({ data, granularity, realStart }: Props) {
  const [hidden, setHidden] = useState<Set<SeriesKey>>(new Set());
  const boundary = data ? boundaryBucket(data, granularity, realStart) : null;
  const points = data ?? [];
  const totals = Object.fromEntries(
    ORDER.map((k) => [k, points.reduce((sum, p) => sum + p[k], 0)]),
  ) as Record<SeriesKey, number>;
  const toggle = (key: SeriesKey) =>
    setHidden((h) => {
      const next = new Set(h);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  const line = (key: SeriesKey) => (
    <Line
      key={key}
      yAxisId="count"
      dataKey={key}
      name={NAMES[key]}
      stroke={COLORS[key]}
      strokeWidth={key === "booked" ? 3 : 2}
      dot={false}
      hide={hidden.has(key)}
      isAnimationActive={false}
    />
  );

  return (
    <section className="card" id="trend" aria-label="Calls and outcomes over time">
      <header className="card-header">
        <h2>
          Calls by outcome{" "}
          <span className="card-hint">{granularity === "hour" ? "by hour" : "by day"} · UTC</span>
        </h2>
        <span className="muted">Click a legend item to hide or show it</span>
      </header>
      {data === null ? (
        <div className="skeleton chart-skeleton" />
      ) : data.length === 0 ? (
        <p className="empty">No calls in this range.</p>
      ) : (
        <ResponsiveContainer width="100%" height={340}>
          <ComposedChart data={points} margin={{ top: 8, right: 16, bottom: 4, left: 0 }}>
            <CartesianGrid vertical={false} stroke="#e3efed" />
            <XAxis
              dataKey="bucket"
              tickFormatter={(v: string) => formatBucket(v, granularity)}
              minTickGap={granularity === "hour" ? 60 : 24}
              tick={{ fontSize: 11, fill: "#5f7f7a" }}
              axisLine={false}
              tickLine={false}
            />
            <YAxis
              yAxisId="count"
              allowDecimals={false}
              tick={{ fontSize: 11, fill: "#5f7f7a" }}
              axisLine={false}
              tickLine={false}
              width={40}
            />
            <Tooltip
              labelFormatter={(v) => formatBucket(String(v), granularity, true)}
              itemSorter={(item) => ORDER.indexOf(item.dataKey as SeriesKey)}
              formatter={(value, name, item) => {
                const point = item?.payload as VolumePoint | undefined;
                const v = Number(value);
                if (name === NAMES.calls || !point?.calls) return [count.format(v), name];
                return [`${count.format(v)} (${pct(v / point.calls)} of calls)`, name];
              }}
            />
            <Legend
              iconType="circle"
              iconSize={8}
              wrapperStyle={{ fontSize: 12, cursor: "pointer" }}
              itemSorter={(item) => ORDER.indexOf(item.dataKey as SeriesKey)}
              onClick={(entry) => {
                const key = ORDER.find((k) => k === entry.dataKey);
                if (key) toggle(key);
              }}
              formatter={(value, entry) => {
                const key = entry.dataKey as SeriesKey;
                const share = key === "calls" || !totals.calls ? "" : ` ${Math.round((totals[key] / totals.calls) * 100)}%`;
                return (
                  <span style={{ opacity: hidden.has(key) ? 0.4 : 1, color: key === "calls" ? "#5f7f7a" : undefined }}>
                    {value}
                    {share} ({count.format(totals[key])})
                  </span>
                );
              }}
            />
            {boundary && (
              <ReferenceLine
                yAxisId="count"
                x={boundary}
                stroke="#e11d48"
                strokeDasharray="4 4"
                label={{ value: "Real data starts", position: "insideTopLeft", fontSize: 12, fill: "#e11d48" }}
              />
            )}
            <Bar
              yAxisId="count"
              dataKey="calls"
              name={NAMES.calls}
              fill={COLORS.calls}
              radius={[4, 4, 0, 0]}
              hide={hidden.has("calls")}
              isAnimationActive={false}
            />
            {OUTCOMES.map((o) => line(o))}
          </ComposedChart>
        </ResponsiveContainer>
      )}
    </section>
  );
}
