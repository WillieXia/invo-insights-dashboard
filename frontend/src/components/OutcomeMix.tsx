import { Cell, Pie, PieChart, ResponsiveContainer, Tooltip } from "recharts";
import { OUTCOMES, OUTCOME_COLORS, OUTCOME_LABELS } from "../types";
import type { SourceOutcomes } from "../types";

const number = new Intl.NumberFormat("en-US");

export function OutcomeMix({ data }: { data: SourceOutcomes[] | null }) {
  const slices = OUTCOMES.map((o) => ({
    key: o,
    name: OUTCOME_LABELS[o],
    value: (data ?? []).reduce((sum, r) => sum + r[o], 0),
  }));
  const total = slices.reduce((sum, s) => sum + s.value, 0);

  return (
    <section className="card" aria-label="Outcome mix">
      <header className="card-header">
        <h2>Outcome mix</h2>
      </header>
      {data === null ? (
        <div className="skeleton chart-skeleton" />
      ) : total === 0 ? (
        <p className="empty">No calls match these filters.</p>
      ) : (
        <div className="mix">
          <div className="mix-chart">
            <ResponsiveContainer width="100%" height="100%">
              <PieChart>
                <Pie
                  data={slices}
                  dataKey="value"
                  nameKey="name"
                  innerRadius="62%"
                  outerRadius="100%"
                  paddingAngle={1.5}
                  startAngle={90}
                  endAngle={-270}
                  stroke="none"
                  isAnimationActive={false}
                >
                  {slices.map((s) => (
                    <Cell key={s.key} fill={OUTCOME_COLORS[s.key]} />
                  ))}
                </Pie>
                <Tooltip formatter={(value) => number.format(Number(value))} />
              </PieChart>
            </ResponsiveContainer>
            <div className="mix-center">
              <strong>{number.format(total)}</strong>
              <span>total calls</span>
            </div>
          </div>
          <ul className="mix-legend">
            {slices.map((s) => (
              <li key={s.key}>
                <span className="dot" style={{ background: OUTCOME_COLORS[s.key] }} aria-hidden="true" />
                <span className="mix-name">{s.name}</span>
                <span className="mix-pct">{Math.round((s.value / total) * 100)}%</span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
