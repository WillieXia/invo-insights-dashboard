import { CartesianGrid, ReferenceLine, ResponsiveContainer, Scatter, ScatterChart, Tooltip, XAxis, YAxis, ZAxis } from "recharts";
import { rate } from "../../insights";
import type { SourceQuality } from "../../types";
import { AXIS, GRID, InsightCard, count, money, pct } from "./InsightCard";

const MIN_ANSWERED = 20;

interface Dot {
  name: string;
  rate: number;
  value: number;
  revenue: number;
  answered: number;
  booked: number;
}

function Bubble(props: { cx?: number; cy?: number; payload?: Dot; size?: number; index?: number }) {
  const { cx, cy, payload, size, index } = props;
  if (cx === undefined || cy === undefined || !payload) return <g />;
  const r = Math.max(5, Math.sqrt((size ?? 100) / Math.PI));
  return (
    <g className="bubble" style={{ ["--i" as string]: index ?? 0 }}>
      <circle cx={cx} cy={cy} r={r} fill="#0d9488" fillOpacity={0.4} stroke="#0d9488" />
      <text x={cx} y={cy - r - 5} textAnchor="middle" fontSize="12" fill="#0f3d3a">
        {payload.name.replace(/^[^-]+ - /, "")}
      </text>
    </g>
  );
}

export function SourceQualityMap({ sources }: { sources: SourceQuality[] | null }) {
  const dots: Dot[] = (sources ?? [])
    .filter((s) => s.answered >= MIN_ANSWERED && s.booked > 0)
    .map((s) => ({
      name: s.source,
      rate: rate(s.booked, s.answered) ?? 0,
      value: s.revenue / s.booked,
      revenue: s.revenue,
      answered: s.answered,
      booked: s.booked,
    }));
  const avgRate = dots.length ? dots.reduce((a, d) => a + d.rate * d.answered, 0) / dots.reduce((a, d) => a + d.answered, 0) : 0;
  const avgValue = dots.length ? dots.reduce((a, d) => a + d.revenue, 0) / dots.reduce((a, d) => a + d.revenue / d.value, 0) : 0;
  const strong = dots.filter((d) => d.rate > avgRate && d.value > avgValue).map((d) => d.name);
  return (
    <InsightCard
      title="Source quality map"
      question="Which sources book often, and which book big? (bubble = booked revenue)"
      takeaway={strong.length ? `Above average on both: ${strong.join(", ")}.` : "No source is above average on both."}
      loading={sources === null}
      empty={dots.length === 0}
      wide
      emptyText={`No source has at least ${MIN_ANSWERED} answered calls and a booking in this range.`}
    >
      <ResponsiveContainer width="100%" height={480} className="quality-plot">
        <ScatterChart margin={{ top: 28, right: 24, bottom: 24, left: 8 }}>
          <CartesianGrid stroke={GRID} />
          <XAxis type="number" dataKey="rate" name="Booking rate" domain={["auto", "auto"]} tickFormatter={(v: number) => `${Math.round(v * 100)}%`} tick={AXIS} axisLine={false} tickLine={false} label={{ value: "Booking rate (of answered calls)", position: "insideBottom", offset: -12, fontSize: 11, fill: "#5f7f7a" }} />
          <YAxis type="number" dataKey="value" name="Average booking" domain={["dataMin - 10", "dataMax + 14"]} tickFormatter={(v: number) => money.format(v)} tick={AXIS} axisLine={false} tickLine={false} width={58} />
          <ZAxis type="number" dataKey="revenue" range={[260, 3200]} />
          <ReferenceLine x={avgRate} stroke="#94a3b8" strokeDasharray="4 3" />
          <ReferenceLine y={avgValue} stroke="#94a3b8" strokeDasharray="4 3" />
          <Tooltip
            cursor={{ strokeDasharray: "3 3" }}
            content={({ payload }) => {
              const d = payload?.[0]?.payload as Dot | undefined;
              if (!d) return null;
              return (
                <div className="insight-tip">
                  <strong>{d.name}</strong>
                  <div>Booking rate {pct(d.rate, 1)}</div>
                  <div>Average booking {money.format(d.value)}</div>
                  <div>Booked revenue {money.format(d.revenue)}</div>
                  <div>{count.format(d.booked)} booked of {count.format(d.answered)} answered calls</div>
                </div>
              );
            }}
          />
          <Scatter data={dots} shape={<Bubble />} isAnimationActive={false} />
        </ScatterChart>
      </ResponsiveContainer>
      <p className="insight-legend">Dashed lines are the all-source average. Top right = strong and valuable.</p>
    </InsightCard>
  );
}
