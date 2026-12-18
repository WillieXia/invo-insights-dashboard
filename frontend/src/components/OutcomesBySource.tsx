import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { OUTCOMES, OUTCOME_COLORS, OUTCOME_LABELS } from "../types";
import type { Outcome, BreakdownRow } from "../types";
import { CHART_MS } from "../motion";

const number = new Intl.NumberFormat("en-US");

function withShare(value: unknown, row: BreakdownRow | undefined): string {
  const count = Number(value);
  if (!row || !row.calls) return number.format(count);
  return `${number.format(count)} (${((count / row.calls) * 100).toFixed(1)}%)`;
}

export function OutcomesBySourceChart({ data }: { data: BreakdownRow[] | null }) {
  return (
    <>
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
              dataKey="label"
              width={210}
              tick={{ fontSize: 12, fill: "#12332f" }}
              axisLine={false}
              tickLine={false}
            />
            <Tooltip
              formatter={(value, name, item) => [
                withShare(value, item?.payload as BreakdownRow | undefined),
                OUTCOME_LABELS[name as Outcome] ?? String(name),
              ]}
              labelFormatter={(label, payload) => {
                const row = payload?.[0]?.payload as BreakdownRow | undefined;
                return row ? `${label} · ${number.format(row.calls)} calls` : String(label);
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
              <Bar key={o} dataKey={o} stackId="outcomes" fill={OUTCOME_COLORS[o]} animationDuration={CHART_MS} animationEasing="ease-out" />
            ))}
          </BarChart>
        </ResponsiveContainer>
      )}
    </>
  );
}
