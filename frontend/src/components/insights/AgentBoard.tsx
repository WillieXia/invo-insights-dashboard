import { useState } from "react";
import { rate } from "../../insights";
import type { AgentStat } from "../../types";
import { InsightCard, count, money, pct } from "./InsightCard";

const MIN_CALLS = 20;
const SHOWN = 5;
const ALL = "all";

interface Row {
  id: string;
  calls: number;
  rate: number;
  gap: number | null;
  value: number | null;
  median: number | null;
}

export function AgentBoard({ agents }: { agents: AgentStat[] | null }) {
  const [order, setOrder] = useState<"rate" | "gap">("gap");
  const [pick, setPick] = useState<string>(ALL);
  const all = agents ?? [];
  const eligible = all.filter((a) => a.calls >= MIN_CALLS);
  const team = all.reduce(
    (t, a) => ({ calls: t.calls + a.calls, booked: t.booked + a.booked, revenue: t.revenue + a.revenue }),
    { calls: 0, booked: 0, revenue: 0 },
  );
  const rows: Row[] = eligible
    .map((a) => ({
      id: a.agent_id,
      calls: a.calls,
      rate: a.booked / a.calls,
      gap: (a.booked - a.expected_booked) / a.calls,
      value: rate(a.revenue, a.booked),
      median: a.median_duration,
    }))
    .sort((a, b) => (order === "gap" ? (b.gap ?? 0) - (a.gap ?? 0) : b.rate - a.rate));
  const selected = pick === ALL ? rows.slice(0, SHOWN) : rows.filter((r) => r.id === pick);
  const average: Row = {
    id: "All agents",
    calls: team.calls,
    rate: team.calls ? team.booked / team.calls : 0,
    gap: null,
    value: rate(team.revenue, team.booked),
    median: null,
  };
  const best = selected[0];
  const max = Math.max(0.01, average.rate, ...selected.map((r) => r.rate));
  const options = [...rows].sort((a, b) => a.id.localeCompare(b.id));
  const valid = pick === ALL || options.some((o) => o.id === pick);
  return (
    <InsightCard
      title="Agent comparison"
      question={`Booking rate on answered calls. "Vs expected" adjusts for each agent's mix of sources. Agents need ${MIN_CALLS}+ calls.`}
      takeaway={
        best && best.gap !== null
          ? `${best.id} books ${pct(best.rate, 1)}, ${Math.abs(best.gap * 100).toFixed(1)} points ${best.gap >= 0 ? "above" : "below"} what their source mix predicts.`
          : null
      }
      loading={agents === null}
      empty={rows.length === 0}
      emptyText={`No agent has ${MIN_CALLS} answered calls in this range.`}
      wide
      actions={
        <div className="agent-controls">
          <label className="agent-pick">
            <span>Agent</span>
            <select value={valid ? pick : ALL} onChange={(e) => setPick(e.target.value)} aria-label="Filter agent comparison">
              <option value={ALL}>Top {SHOWN}</option>
              {options.map((o) => (
                <option key={o.id} value={o.id}>
                  {o.id}
                </option>
              ))}
            </select>
          </label>
          {pick === ALL && (
            <div className="segmented" role="group" aria-label="Sort agents">
              <button type="button" aria-pressed={order === "gap"} onClick={() => setOrder("gap")}>
                Vs expected
              </button>
              <button type="button" aria-pressed={order === "rate"} onClick={() => setOrder("rate")}>
                Booking rate
              </button>
            </div>
          )}
        </div>
      }
    >
      <table className="agent-table is-compact">
        <thead>
          <tr>
            <th>Agent</th>
            <th>Calls</th>
            <th>Booking rate</th>
            <th>Vs expected</th>
            <th>Avg booking</th>
          </tr>
        </thead>
        <tbody>
          {[...(valid ? selected : rows.slice(0, SHOWN)), average].map((r) => (
            <tr key={r.id} className={r === average ? "agent-average" : undefined}>
              <td>{r.id}</td>
              <td>{count.format(r.calls)}</td>
              <td>
                <span className="stage-track small">
                  <span style={{ width: `${(r.rate / max) * 100}%`, background: r === average ? "#94a3b8" : "#0d9488" }} />
                </span>{" "}
                {pct(r.rate, 1)}
              </td>
              <td className={r.gap === null ? undefined : r.gap >= 0 ? "gap-up" : "gap-down"}>
                {r.gap === null ? "" : `${r.gap >= 0 ? "+" : ""}${(r.gap * 100).toFixed(1)} pts`}
              </td>
              <td>{r.value === null ? "n/a" : money.format(r.value)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </InsightCard>
  );
}
