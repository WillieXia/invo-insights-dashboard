import { Cell, Pie, PieChart, ResponsiveContainer, Tooltip } from "recharts";
import type { SourceOutcomes } from "../types";
import type { SourceMetric } from "./SourceTrend";
import { OTHER_KEY, OTHER_NAME, SOURCE_PALETTE, TOP_SOURCES } from "./sourceColors";

const count = new Intl.NumberFormat("en-US");
const pct = (value: number) => `${(value * 100).toFixed(1)}%`;

interface Slice {
  key: string;
  name: string;
  value: number;
  share: number;
  color: string;
  detail: string | null;
}

export function rankedSourceIds(rows: SourceOutcomes[] | null, metric: SourceMetric): string[] {
  return (rows ?? [])
    .filter((r) => metricValue(r, metric) > 0)
    .sort((a, b) => metricValue(b, metric) - metricValue(a, metric))
    .map((r) => r.source_id);
}

function metricValue(r: SourceOutcomes, metric: SourceMetric): number {
  if (metric === "calls") return r.total;
  if (metric === "answered") return r.answered;
  if (metric === "booked") return r.booked;
  return r.qualified_lead;
}

function detailOf(r: SourceOutcomes, metric: SourceMetric): string | null {
  if (metric === "answered" && r.total) return `${pct(r.answered / r.total)} of its calls`;
  if (metric === "booked" && r.answered) return `${pct(r.booked / r.answered)} of its answered calls`;
  if (metric === "qualified_leads" && r.answered) return `${pct(r.qualified_lead / r.answered)} of its answered calls`;
  return null;
}

export function SourceBreakdown({ metric, rows, title }: { metric: SourceMetric; rows: SourceOutcomes[] | null; title: string }) {
  const ranked = (rows ?? []).filter((r) => metricValue(r, metric) > 0).sort((a, b) => metricValue(b, metric) - metricValue(a, metric));
  const total = ranked.reduce((sum, r) => sum + metricValue(r, metric), 0);
  const slices: Slice[] = ranked.slice(0, TOP_SOURCES).map((r, i) => ({
    key: r.source_id,
    name: r.source,
    value: metricValue(r, metric),
    share: metricValue(r, metric) / total,
    color: SOURCE_PALETTE[i],
    detail: detailOf(r, metric),
  }));
  const rest = ranked.slice(TOP_SOURCES);
  if (rest.length) {
    const value = rest.reduce((sum, r) => sum + metricValue(r, metric), 0);
    slices.push({ key: OTHER_KEY, name: OTHER_NAME, value, share: value / total, color: SOURCE_PALETTE[TOP_SOURCES], detail: `${rest.length} sources` });
  }

  return (
    <section className="card detail-card" aria-label="Share by source">
      <header className="card-header">
        <h3>
          Share of the range <span className="card-hint">{count.format(total)} total</span>
        </h3>
      </header>
      {rows === null ? (
        <div className="skeleton chart-skeleton" />
      ) : slices.length === 0 ? (
        <p className="empty">Nothing for this step with the current filters.</p>
      ) : (
        <div className="source-pie">
          <div className="source-pie-chart">
            <ResponsiveContainer width="100%" height={180}>
              <PieChart>
                <Pie data={slices} dataKey="value" nameKey="name" innerRadius="58%" outerRadius="92%" paddingAngle={1} isAnimationActive={false}>
                  {slices.map((s) => (
                    <Cell key={s.key} fill={s.color} />
                  ))}
                </Pie>
                <Tooltip
                  formatter={(value, _name, item) => {
                    const slice = item?.payload as Slice;
                    const extra = slice.detail ? ` · ${slice.detail}` : "";
                    return [`${count.format(Number(value))} (${pct(slice.share)} of ${title.toLowerCase()})${extra}`, slice.name];
                  }}
                />
              </PieChart>
            </ResponsiveContainer>
            <div className="source-pie-center">
              <strong>{count.format(total)}</strong>
              <span>{title.toLowerCase()}</span>
            </div>
          </div>
          <ul className="source-pie-legend">
            {slices.map((s) => (
              <li key={s.key}>
                <i style={{ background: s.color }} />
                <span className="source-pie-name">{s.name}</span>
                <span className="source-pie-value">
                  {pct(s.share)} <em>({count.format(s.value)})</em>
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
