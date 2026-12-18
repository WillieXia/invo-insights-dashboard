import { useState } from "react";
import { Area, AreaChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import type { Delta } from "../period";
import { formatBucket } from "../format";
import type { Granularity, SeriesPoint } from "../types";
import { DeltaBadge } from "./DeltaBadge";
import { InfoHint } from "./InfoHint";
import { LoadingIndicator, busyClass } from "./Loading";
import { AnimatedNumber } from "../motion";

export interface MetricTile {
  key: string;
  label: string;
  value: string;
  note: string;
  accent: string;
  hint?: string;
  invert?: boolean;
  delta: Delta | null | undefined;
  emptyText: string;
  series: (point: SeriesPoint) => number | null;
  format: (value: number) => string;
}

interface Props {
  id: string;
  tiles: MetricTile[] | null;
  label: string | null;
  history: SeriesPoint[] | null;
  granularity: Granularity;
  busy: boolean;
  historyBusy: boolean;
}

function History({
  id,
  tile,
  history,
  granularity,
  busy,
  onClose,
}: {
  id: string;
  tile: MetricTile;
  history: SeriesPoint[] | null;
  granularity: Granularity;
  busy: boolean;
  onClose: () => void;
}) {
  const points = (history ?? []).map((d) => ({ bucket: d.bucket, value: tile.series(d) }));
  const values = points.map((p) => p.value).filter((v): v is number => v !== null);
  const fill = `${id}-${tile.key}-fill`;

  return (
    <section
      className={busyClass("card metric-history", busy)}
      id={`${id}-history`}
      aria-label={`${tile.label} by ${granularity}`}
    >
      <LoadingIndicator busy={busy} />
      <header className="card-header">
        <h2>
          {tile.label} <span className="card-hint">{granularity === "hour" ? "by hour" : "by day"} · UTC</span>
        </h2>
        <button type="button" className="history-close" onClick={onClose}>
          Close
        </button>
      </header>
      {history === null ? (
        <div className="skeleton chart-skeleton" />
      ) : values.length === 0 ? (
        <p className="empty">No daily values for this metric with the current filters.</p>
      ) : (
        <ResponsiveContainer width="100%" height={220}>
          <AreaChart data={points} margin={{ top: 8, right: 12, bottom: 0, left: 0 }}>
            <defs>
              <linearGradient id={fill} x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor={tile.accent} stopOpacity={0.35} />
                <stop offset="100%" stopColor={tile.accent} stopOpacity={0.02} />
              </linearGradient>
            </defs>
            <CartesianGrid vertical={false} stroke="#e3efed" />
            <XAxis
              dataKey="bucket"
              tickFormatter={(v: string) => formatBucket(v, granularity)}
              tick={{ fontSize: 11, fill: "#5f7f7a" }}
              axisLine={false}
              tickLine={false}
              minTickGap={granularity === "hour" ? 60 : 24}
            />
            <YAxis
              tickFormatter={(v: number) => tile.format(v)}
              tick={{ fontSize: 11, fill: "#5f7f7a" }}
              axisLine={false}
              tickLine={false}
              width={72}
            />
            <Tooltip
              labelFormatter={(v) => formatBucket(String(v), granularity, true)}
              formatter={(value) => [typeof value === "number" ? tile.format(value) : "n/a", tile.label]}
            />
            <Area
              type="monotone"
              dataKey="value"
              stroke={tile.accent}
              strokeWidth={2}
              fill={`url(#${fill})`}
              connectNulls={false}
              isAnimationActive={false}
            />
          </AreaChart>
        </ResponsiveContainer>
      )}
    </section>
  );
}

export function MetricStrip({ id, tiles, label, history, granularity, busy, historyBusy }: Props) {
  const [open, setOpen] = useState<string | null>(null);
  const current = tiles?.find((t) => t.key === open) ?? null;

  return (
    <>
      <div className={busyClass("kpi-strip", busy)}>
        <LoadingIndicator busy={busy} />
        {tiles === null
          ? Array.from({ length: 4 }, (_, i) => <div key={i} className="kpi skeleton" />)
          : tiles.map((t, i) => (
              <div
                key={t.key}
                className={`kpi kpi-expandable${open === t.key ? " is-open" : ""}`}
                style={{ ["--i" as string]: i }}
              >
                <button
                  type="button"
                  className="kpi-toggle"
                  aria-expanded={open === t.key}
                  aria-controls={`${id}-history`}
                  onClick={() => setOpen(open === t.key ? null : t.key)}
                >
                  <span className="sr-only">
                    {open === t.key ? "Hide" : "Show"} {t.label} history
                  </span>
                </button>
                <div className="kpi-head">
                  <span className="kpi-icon" style={{ color: t.accent }} aria-hidden="true" />
                  <span className="kpi-label">{t.label}</span>
                  {t.hint && <InfoHint text={t.hint} />}
                </div>
                <div className="kpi-row">
                  <span className="kpi-value">
                    <AnimatedNumber text={t.value} />
                  </span>
                  <DeltaBadge delta={t.delta} label={label} emptyText={t.emptyText} invert={t.invert} />
                </div>
                <div className="kpi-foot">
                  <span className="kpi-note">{t.note}</span>
                  <span className="kpi-more" aria-hidden="true">
                    {open === t.key ? "Hide history ▴" : "History ▾"}
                  </span>
                </div>
              </div>
            ))}
      </div>
      {current && (
        <History
          id={id}
          tile={current}
          history={history}
          granularity={granularity}
          busy={busy || historyBusy}
          onClose={() => setOpen(null)}
        />
      )}
    </>
  );
}
