import { Area, AreaChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { formatBucket } from "../format";
import type { Granularity, SeriesPoint } from "../types";

import { OTHER_KEY as OTHER, OTHER_NAME, SOURCE_PALETTE as PALETTE, TOP_SOURCES as TOP } from "./sourceColors";

export type SourceMetric = "calls" | "answered" | "booked" | "qualified_lead";

const count = new Intl.NumberFormat("en-US");

interface Props {
  metric: SourceMetric;
  rows: SeriesPoint[] | null;
  granularity: Granularity;
  order?: string[];
}

export function SourceTrend({ metric, rows, granularity, order }: Props) {
  const totals = new Map<string, number>();
  const names = new Map<string, string>([[OTHER, OTHER_NAME]]);
  for (const r of rows ?? []) {
    const id = r.key ?? OTHER;
    totals.set(id, (totals.get(id) ?? 0) + r[metric]);
    names.set(id, r.label ?? OTHER_NAME);
  }
  const rankOf = (id: string) => {
    const at = order ? order.indexOf(id) : -1;
    return at < 0 ? Number.MAX_SAFE_INTEGER : at;
  };
  const ranked = [...totals.entries()].filter(([, n]) => n > 0).sort((a, b) => rankOf(a[0]) - rankOf(b[0]) || b[1] - a[1]);
  const top = ranked.slice(0, TOP).map(([id]) => id);
  const keys = ranked.length > TOP ? [...top, OTHER] : top;
  const buckets = new Map<string, Record<string, number | string>>();
  for (const r of rows ?? []) {
    const point = buckets.get(r.bucket) ?? { bucket: r.bucket, total: 0 };
    const key = r.key !== null && top.includes(r.key) ? r.key : OTHER;
    if (keys.includes(key)) point[key] = Number(point[key] ?? 0) + r[metric];
    point.total = Number(point.total) + r[metric];
    buckets.set(r.bucket, point);
  }
  const points = [...buckets.values()];
  const grand = ranked.reduce((sum, [, n]) => sum + n, 0);
  const shareOf = (key: string) =>
    key === OTHER ? ranked.slice(TOP).reduce((sum, [, n]) => sum + n, 0) : (totals.get(key) ?? 0);

  return (
    <section className="card detail-card" aria-label="Over time, by source">
      <header className="card-header">
        <h3>
          Over time <span className="card-hint">{granularity === "hour" ? "by hour" : "by day"} · UTC</span>
        </h3>
      </header>
      {rows === null ? (
        <div className="skeleton chart-skeleton" />
      ) : grand === 0 ? (
        <p className="empty">No calls for this step with the current filters.</p>
      ) : (
        <ResponsiveContainer width="100%" height={310}>
          <AreaChart data={points} margin={{ top: 8, right: 16, bottom: 0, left: 0 }}>
            <CartesianGrid vertical={false} stroke="#e3efed" />
            <XAxis
              dataKey="bucket"
              tickFormatter={(v: string) => formatBucket(v, granularity)}
              minTickGap={granularity === "hour" ? 60 : 24}
              tick={{ fontSize: 11, fill: "#5f7f7a" }}
              axisLine={false}
              tickLine={false}
            />
            <YAxis allowDecimals={false} tick={{ fontSize: 11, fill: "#5f7f7a" }} axisLine={false} tickLine={false} width={40} />
            <Tooltip
              contentStyle={{ padding: "6px 8px", fontSize: 11, lineHeight: 1.3 }}
              itemStyle={{ padding: 0, fontSize: 11 }}
              labelStyle={{ fontSize: 11, marginBottom: 2 }}
              labelFormatter={(v, payload) => {
                const total = Number(payload?.[0]?.payload?.total ?? 0);
                return `${formatBucket(String(v), granularity, true)} · ${count.format(total)} total`;
              }}
              itemSorter={(item) => -Number(item.value ?? 0)}
              formatter={(value, name, item) => {
                const total = Number(item?.payload?.total ?? 0);
                const v = Number(value);
                return [total ? `${count.format(v)} (${((v / total) * 100).toFixed(1)}%)` : count.format(v), name];
              }}
            />
            <Legend
              iconType="circle"
              iconSize={8}
              wrapperStyle={{ fontSize: 12 }}
              itemSorter={(item) => keys.indexOf(String(item.dataKey))}
              formatter={(_value, entry) => {
                const key = String(entry.dataKey);
                return `${names.get(key) ?? key} ${Math.round((shareOf(key) / grand) * 100)}% (${count.format(shareOf(key))})`;
              }}
            />
            {keys.map((k, i) => (
              <Area
                key={k}
                type="monotone"
                dataKey={k}
                name={names.get(k) ?? k}
                stackId="sources"
                stroke={PALETTE[i % PALETTE.length]}
                fill={PALETTE[i % PALETTE.length]}
                fillOpacity={0.55}
                isAnimationActive={false}
              />
            ))}
          </AreaChart>
        </ResponsiveContainer>
      )}
    </section>
  );
}
