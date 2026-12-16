import { useState } from "react";
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { OUTCOMES, OUTCOME_COLORS, OUTCOME_LABELS } from "../types";
import type { Outcome, SourceOutcomes } from "../types";

export function OutcomesBySource({ data }: { data: SourceOutcomes[] | null }) {
  const [mode, setMode] = useState<"count" | "percent">("count");

  return (
    <section className="card" id="sources" aria-label="Call outcomes by marketing source">
      <header className="card-header">
        <h2>Outcomes by source</h2>
        <div className="segmented" role="group" aria-label="Chart mode">
          <button type="button" aria-pressed={mode === "count"} onClick={() => setMode("count")}>
            Calls
          </button>
          <button type="button" aria-pressed={mode === "percent"} onClick={() => setMode("percent")}>
            Share
          </button>
        </div>
      </header>
      {data === null ? (
        <div className="skeleton chart-skeleton" />
      ) : data.length === 0 ? (
        <p className="empty">No calls match these filters.</p>
      ) : (
        <ResponsiveContainer width="100%" height={Math.max(240, data.length * 30 + 60)}>
          <BarChart
            data={data}
            layout="vertical"
            stackOffset={mode === "percent" ? "expand" : "none"}
            margin={{ top: 4, right: 8, bottom: 4, left: 0 }}
            barCategoryGap="30%"
          >
            <CartesianGrid horizontal={false} stroke="#e3efed" />
            <XAxis
              type="number"
              tickFormatter={(v: number) => (mode === "percent" ? `${Math.round(v * 100)}%` : String(v))}
              tick={{ fontSize: 11, fill: "#5f7f7a" }}
              axisLine={false}
              tickLine={false}
            />
            <YAxis
              type="category"
              dataKey="source"
              width={210}
              tick={{ fontSize: 12, fill: "#12332f" }}
              axisLine={false}
              tickLine={false}
            />
            <Tooltip
              formatter={(value, name) => [String(value), OUTCOME_LABELS[name as Outcome] ?? String(name)]}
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
