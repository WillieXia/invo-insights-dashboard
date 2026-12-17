import { useMemo } from "react";
import { formatRoas, formatUsd, spendMetrics } from "../spend";
import type { Validity } from "../spend";
import type { OfficeMetrics } from "../types";
import { LoadingIndicator, busyClass } from "./Loading";

const number = new Intl.NumberFormat("en-US");
const percent = (part: number, whole: number) => (whole ? `${((part / whole) * 100).toFixed(1)}%` : "n/a");

function paidMetrics(o: OfficeMetrics, valid: Validity) {
  return spendMetrics({ spend: o.spend, calls: o.calls, booked: o.paid_booked, revenue: o.paid_revenue }, valid);
}

export function OfficeTable({ data, valid, busy }: { data: OfficeMetrics[] | null; valid: Validity; busy: boolean }) {
  const ranked = useMemo(() => [...(data ?? [])].sort((a, b) => b.revenue - a.revenue), [data]);
  const max = Math.max(1, ...ranked.map((o) => o.revenue));
  return (
    <section className={busyClass("card", busy)} id="offices" aria-label="Office performance">
      <LoadingIndicator busy={busy} />
      <header className="card-header">
        <h2>Offices</h2>
        <span className="muted">
          ROAS uses paid-campaign revenue · spend is allocated by each office's share of campaign calls
        </span>
      </header>
      {data === null ? (
        <div className="skeleton chart-skeleton" />
      ) : data.length === 0 ? (
        <p className="empty">No calls match these filters.</p>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Office</th>
                <th>Booked revenue</th>
                <th className="num">Est. ad spend</th>
                <th className="num">ROAS</th>
                <th className="num">Ad cost / booking</th>
                <th className="num">Calls</th>
                <th className="num">Answer rate</th>
                <th className="num">Booked</th>
                <th className="num">Booking rate</th>
                <th className="num">Agents</th>
                <th className="num">Rev / agent</th>
              </tr>
            </thead>
            <tbody>
              {ranked.map((o) => {
                const m = paidMetrics(o, valid);
                return (
                  <tr key={o.location_id}>
                    <td className="strong">{o.name}</td>
                    <td>
                      <span className="office-bar">
                        <span style={{ width: `${(o.revenue / max) * 100}%` }} />
                      </span>
                      <span className="office-revenue">{formatUsd(o.revenue)}</span>
                    </td>
                    <td className="num">{formatUsd(o.spend)}</td>
                    <td className={`num${m.roas !== null && m.roas < 1 ? " is-loss" : ""}`}>{formatRoas(m.roas)}</td>
                    <td className="num">{formatUsd(m.costPerBooking, true)}</td>
                    <td className="num">{number.format(o.calls)}</td>
                    <td className="num">{percent(o.answered, o.calls)}</td>
                    <td className="num">{number.format(o.booked)}</td>
                    <td className="num">{percent(o.booked, o.answered)}</td>
                    <td className="num">{number.format(o.agents)}</td>
                    <td className="num">{o.agents ? formatUsd(o.revenue / o.agents) : "n/a"}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
