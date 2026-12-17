import { Area, AreaChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { formatBucket } from "../format";
import type { Granularity, SourceHistoryPoint } from "../types";

export type SourceMetric = "calls" | "answered" | "booked" | "qualified_leads";

const TOP = 6;
const OTHER = "__other__";
const PALETTE = ["#0d9488", "#6366f1", "#f59e0b", "#ec4899", "#0ea5e9", "#84cc16", "#94a3b8"];
const count = new Intl.NumberFormat("en-US");

interface Props {
  id: string;
  title: string;
  metric: SourceMetric;
  rows: SourceHistoryPoint[] | null;
  granularity: Granularity;
  onClose: () => void;
}

export function SourceHistory({ id, title, metric, rows, granularity, onClose }: Props) {
  const totals = new Map<string, number>();
  const names = new Map<string, string>([[OTHER, "Other sources"]]);
  for (const r of rows ?? []) {
    totals.set(r.source_id, (totals.get(r.source_id) ?? 0) + r[metric]);
    names.set(r.source_id, r.source);
  }
  const ranked = [...totals.entries()].filter(([, n]) => n > 0).sort((a, b) => b[1] - a[1]);
  const top = ranked.slice(0, TOP).map(([id]) => id);
  const keys = ranked.length > TOP ? [...top, OTHER] : top;
  const buckets = new Map<string, Record<string, number | string>>();
  for (const r of rows ?? []) {
    const point = buckets.get(r.bucket) ?? { bucket: r.bucket, total: 0 };
    const key = top.includes(r.source_id) ? r.source_id : OTHER;
    if (keys.includes(key)) point[key] = Number(point[key] ?? 0) + r[metric];
    point.total = Number(point.total) + r[metric];
    buckets.set(r.bucket, point);
  }
  const points = [...buckets.values()];
  const grand = ranked.reduce((sum, [, n]) => sum + n, 0);
  const shareOf = (key: string) =>
    key === OTHER ? ranked.slice(TOP).reduce((sum, [, n]) => sum + n, 0) : (totals.get(key) ?? 0);

  return (
    <section className="card metric-history" id={id} aria-label={`${title} by source`}>
      <header className="card-header">
        <h2>
          {title} by source <span className="card-hint">{granularity === "hour" ? "by hour" : "by day"} · UTC</span>
        </h2>
        <button type="button" className="history-close" onClick={onClose}>
          Close
        </button>
      </header>
      {rows === null ? (
        <div className="skeleton chart-skeleton" />
      ) : grand === 0 ? (
        <p className="empty">No calls for this step with the current filters.</p>
      ) : (
        <ResponsiveContainer width="100%" height={280}>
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
