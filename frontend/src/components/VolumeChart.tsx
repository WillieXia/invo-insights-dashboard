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
import type { Granularity, VolumePoint } from "../types";

interface Props {
  data: VolumePoint[] | null;
  granularity: Granularity;
  hourlyAllowed: boolean;
  onGranularityChange: (g: Granularity) => void;
  realStart: string | null;
}

function formatBucket(iso: string, granularity: Granularity): string {
  const d = new Date(iso);
  const day = d.toLocaleDateString("en-US", { month: "short", day: "numeric", timeZone: "UTC" });
  if (granularity === "day") return day;
  const hour = d.toLocaleTimeString("en-US", { hour: "numeric", timeZone: "UTC" });
  return `${day} ${hour}`;
}

const BUCKET_MS: Record<Granularity, number> = { hour: 3_600_000, day: 86_400_000 };

function boundaryBucket(data: VolumePoint[], granularity: Granularity, realStart: string | null): string | null {
  if (!realStart) return null;
  const at = Date.parse(realStart);
  const hit = data.find((p) => {
    const start = Date.parse(p.bucket);
    return start <= at && at < start + BUCKET_MS[granularity];
  });
  return hit && hit.bucket !== data[0].bucket ? hit.bucket : null;
}

export function VolumeChart({ data, granularity, hourlyAllowed, onGranularityChange, realStart }: Props) {
  const boundary = data ? boundaryBucket(data, granularity, realStart) : null;
  return (
    <section className="card" id="volume" aria-label="Call volume over time">
      <header className="card-header">
        <h2>
          Call volume <span className="card-hint">UTC</span>
        </h2>
        <div className="segmented" role="group" aria-label="Granularity">
          <button
            type="button"
            aria-pressed={granularity === "hour"}
            disabled={!hourlyAllowed}
            title={hourlyAllowed ? undefined : "Hourly view is available for ranges up to 31 days"}
            onClick={() => onGranularityChange("hour")}
          >
            Hourly
          </button>
          <button type="button" aria-pressed={granularity === "day"} onClick={() => onGranularityChange("day")}>
            Daily
          </button>
        </div>
      </header>
      {data === null ? (
        <div className="skeleton chart-skeleton" />
      ) : data.length === 0 ? (
        <p className="empty">No calls in this range.</p>
      ) : (
        <ResponsiveContainer width="100%" height={280}>
          <ComposedChart data={data} margin={{ top: 8, right: 16, bottom: 4, left: 0 }}>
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
              allowDecimals={false}
              tick={{ fontSize: 11, fill: "#5f7f7a" }}
              axisLine={false}
              tickLine={false}
              width={40}
            />
            <Tooltip labelFormatter={(v) => formatBucket(String(v), granularity)} />
            <Legend iconType="circle" iconSize={8} wrapperStyle={{ fontSize: 12 }} />
            {boundary && (
              <ReferenceLine
                x={boundary}
                stroke="#e11d48"
                strokeDasharray="4 4"
                label={{ value: "Real data starts", position: "insideTopLeft", fontSize: 12, fill: "#e11d48" }}
              />
            )}
            <Bar dataKey="calls" name="Calls" fill="#99e6d8" radius={[4, 4, 0, 0]} isAnimationActive={false} />
            <Line dataKey="booked" name="Booked" stroke="#0f766e" strokeWidth={2.5} dot={false} isAnimationActive={false} />
          </ComposedChart>
        </ResponsiveContainer>
      )}
    </section>
  );
}
