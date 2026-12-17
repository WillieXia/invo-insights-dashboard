import { useEffect, useLayoutEffect, useMemo, useState } from "react";
import {
  Bar,
  CartesianGrid,
  ComposedChart,
  Legend,
  Line,
  ReferenceArea,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { formatBucket } from "../format";
import { movingAverage, zoomSlice } from "../series";
import { OUTCOMES, OUTCOME_COLORS, OUTCOME_LABELS } from "../types";
import type { Granularity, SourceOutcomes, VolumePoint } from "../types";
import { LoadingIndicator, busyClass } from "./Loading";
import { OutcomesBySourceChart } from "./OutcomesBySource";

interface Props {
  data: VolumePoint[] | null;
  granularity: Granularity;
  realStart: string | null;
  sources: SourceOutcomes[] | null;
  busy: boolean;
  sourcesBusy: boolean;
}

type SeriesKey = "calls" | (typeof OUTCOMES)[number];

const ORDER: SeriesKey[] = ["calls", ...OUTCOMES];
const NAMES: Record<SeriesKey, string> = { calls: "Calls", ...OUTCOME_LABELS };
const COLORS: Record<SeriesKey, string> = { calls: "#ccefe9", ...OUTCOME_COLORS, unknown: "#64748b" };

const WINDOWS: Record<Granularity, number> = { day: 7, hour: 24 };
const WINS: SeriesKey[] = ["booked", "qualified_lead"];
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

export function CallTrend({ data, granularity, realStart, sources, busy, sourcesBusy }: Props) {
  const [view, setView] = useState<"time" | "source">("time");
  const [hidden, setHidden] = useState<Set<SeriesKey>>(new Set());
  const boundary = data ? boundaryBucket(data, granularity, realStart) : null;
  const [zoom, setZoom] = useState<{ from: string; to: string } | null>(null);
  const [drag, setDrag] = useState<{ from: string; to: string } | null>(null);
  const [smooth, setSmooth] = useState(false);
  useEffect(() => {
    const showSources = () => {
      if (window.location.hash === "#sources") setView("source");
    };
    showSources();
    window.addEventListener("hashchange", showSources);
    return () => window.removeEventListener("hashchange", showSources);
  }, []);
  const [fillVersion, setFillVersion] = useState(0);
  useEffect(() => {
    setZoom(null);
    setDrag(null);
  }, [data]);
  useLayoutEffect(() => {
    if (data && data.length > 0) setFillVersion((v) => v + 1);
  }, [data]);
  const all = data ?? [];
  const points = useMemo(() => {
    const base = smooth ? movingAverage(all, [...OUTCOMES], WINDOWS[granularity], BUCKET_MS[granularity]) : all;
    return zoom ? zoomSlice(base, zoom.from, zoom.to) : base;
  }, [all, smooth, granularity, zoom]);
  const showWinsOnly = () => setHidden(new Set(OUTCOMES.filter((o) => !WINS.includes(o))));
  const finishDrag = () => {
    if (drag && drag.from !== drag.to) setZoom(drag);
    setDrag(null);
  };
  const visible = zoom ? zoomSlice(all, zoom.from, zoom.to) : all;
  const totals = Object.fromEntries(
    ORDER.map((k) => [k, visible.reduce((sum, p) => sum + p[k], 0)]),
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
      strokeWidth={key === "booked" ? 3.5 : 2.5}
      dot={false}
      activeDot={{ r: 5, strokeWidth: 2, stroke: "#fff" }}
      hide={hidden.has(key)}
      isAnimationActive={false}
    />
  );

  return (
    <section className={busyClass("card", view === "time" ? busy : sourcesBusy)} id="trend" aria-label="Calls and outcomes">
      <LoadingIndicator busy={view === "time" ? busy : sourcesBusy} />
      <header className="card-header">
        <h2>
          {view === "time" ? "Calls by outcome" : "Outcomes by source"}{" "}
          <span className="card-hint">{view === "time" ? `${granularity === "hour" ? "by hour" : "by day"} · UTC` : "share of each source's calls on hover"}</span>
        </h2>
        <div className="trend-controls">
          <div className="segmented" role="group" aria-label="Chart view">
            <button type="button" aria-pressed={view === "time"} onClick={() => setView("time")}>
              Over time
            </button>
            <button type="button" aria-pressed={view === "source"} onClick={() => setView("source")}>
              By source
            </button>
          </div>
        </div>
      </header>
      {view === "source" ? (
        <OutcomesBySourceChart data={sources} />
      ) : (
        <>
      <div className="trend-toolbar">
        <div className="trend-controls">
          <div className="segmented" role="group" aria-label="Which outcomes to show">
            <button type="button" aria-pressed={hidden.size === 0} onClick={() => setHidden(new Set())}>
              All outcomes
            </button>
            <button type="button" aria-pressed={WINS.every((k) => !hidden.has(k)) && hidden.size === OUTCOMES.length - WINS.length} onClick={showWinsOnly}>
              Wins only
            </button>
          </div>
          <button type="button" className="pill-toggle" aria-pressed={smooth} onClick={() => setSmooth((v) => !v)}>
            {WINDOWS[granularity]}-{granularity === "day" ? "day" : "hour"} average
          </button>
          {zoom && (
            <button type="button" className="pill-toggle is-reset" onClick={() => setZoom(null)}>
              Reset zoom
            </button>
          )}
        </div>
      </div>
      <p className="trend-hint">
        {zoom ? "Zoomed in. " : ""}Drag across the chart to zoom into a stretch of time. Click a legend item to hide or show it.
        {smooth ? " Lines show a moving average; bars show the actual calls." : ""}
      </p>
      {data === null ? (
        <div className="skeleton chart-skeleton" />
      ) : data.length === 0 ? (
        <p className="empty">No calls in this range.</p>
      ) : (
        <div className="trend-plot" key={fillVersion}>
        <ResponsiveContainer width="100%" height={380}>
          <ComposedChart
            data={points}
            margin={{ top: 8, right: 16, bottom: 4, left: 0 }}
            onMouseDown={(state) => {
              const label = state?.activeLabel;
              if (label !== undefined) setDrag({ from: String(label), to: String(label) });
            }}
            onMouseMove={(state) => {
              const label = state?.activeLabel;
              if (drag && label !== undefined) setDrag({ ...drag, to: String(label) });
            }}
            onMouseUp={finishDrag}
            onMouseLeave={() => setDrag(null)}
          >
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
                if (smooth && name !== NAMES.calls) return [`${v.toFixed(1)} per ${granularity}`, name];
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
            {drag && drag.from !== drag.to && (
              <ReferenceArea yAxisId="count" x1={drag.from} x2={drag.to} fill="#0d9488" fillOpacity={0.12} stroke="#0d9488" strokeOpacity={0.4} />
            )}
          </ComposedChart>
        </ResponsiveContainer>
        </div>
      )}
        </>
      )}
    </section>
  );
}
