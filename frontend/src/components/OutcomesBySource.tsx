import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { OUTCOMES, OUTCOME_COLORS, OUTCOME_LABELS } from "../types";
import type { Outcome, SourceOutcomes } from "../types";

const number = new Intl.NumberFormat("en-US");

function withShare(value: unknown, row: SourceOutcomes | undefined): string {
  const count = Number(value);
  if (!row || !row.total) return number.format(count);
  return `${number.format(count)} (${((count / row.total) * 100).toFixed(1)}%)`;
}

export function OutcomesBySource({ data }: { data: SourceOutcomes[] | null }) {
  return (
    <section className="card" id="sources" aria-label="Call outcomes by marketing source">
      <header className="card-header">
        <h2>Outcomes by source</h2>
        <span className="muted">Hover a bar for counts and each outcome's share of that source's calls</span>
      </header>
      {data === null ? (
        <div className="skeleton chart-skeleton" />
      ) : data.length === 0 ? (
        <p className="empty">No calls match these filters.</p>
      ) : (
        <ResponsiveContainer width="100%" height={Math.max(240, data.length * 30 + 60)}>
          <BarChart data={data} layout="vertical" margin={{ top: 4, right: 8, bottom: 4, left: 0 }} barCategoryGap="30%">
            <CartesianGrid horizontal={false} stroke="#e3efed" />
            <XAxis type="number" tick={{ fontSize: 11, fill: "#5f7f7a" }} axisLine={false} tickLine={false} />
            <YAxis
              type="category"
              dataKey="source"
              width={210}
              tick={{ fontSize: 12, fill: "#12332f" }}
              axisLine={false}
              tickLine={false}
            />
            <Tooltip
              formatter={(value, name, item) => [
                withShare(value, item?.payload as SourceOutcomes | undefined),
                OUTCOME_LABELS[name as Outcome] ?? String(name),
              ]}
              labelFormatter={(label, payload) => {
                const row = payload?.[0]?.payload as SourceOutcomes | undefined;
                return row ? `${label} · ${number.format(row.total)} calls` : String(label);
              }}
              cursor={{ fill: "rgba(20,184,166,0.06)" }}
            />
            <Legend
              iconType="circle"
              iconSize={8}
              wrapperStyle={{ fontSize: 12 }}
              formatter={(value) => OUTCOME_LABELS[value as Outcome] ?? String(value)}
            />
            {OUTCOMES.map((o) => (
              <Bar key={o} dataKey={o} stackId="outcomes" fill={OUTCOME_COLORS[o]} isAnimationActive={false} />
            ))}
          </BarChart>
        </ResponsiveContainer>
      )}
    </section>
  );
}
