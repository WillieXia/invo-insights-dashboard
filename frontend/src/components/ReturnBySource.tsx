import { SPEND_HINTS, formatRoas, formatUsd, spendMetrics } from "../spend";
import type { Validity } from "../spend";
import type { SourceOutcomes } from "../types";
import { InfoHint } from "./InfoHint";
import { LoadingIndicator, busyClass } from "./Loading";

interface Props {
  data: SourceOutcomes[] | null;
  valid: Validity;
  busy: boolean;
}

export function ReturnBySource({ data, valid, busy }: Props) {
  const rows = (data ?? [])
    .map((r) => ({
      row: r,
      paid: r.spend > 0,
      m: spendMetrics({ spend: r.spend, calls: r.total, booked: r.booked, revenue: r.revenue }, valid),
    }))
    .sort(
      (a, b) =>
        Number(a.paid) - Number(b.paid) ||
        (b.m.roas ?? -1) - (a.m.roas ?? -1) ||
        b.row.spend - a.row.spend ||
        b.row.revenue - a.row.revenue,
    );
  const maxRoas = Math.max(0, ...rows.map((r) => r.m.roas ?? 0));

  return (
    <section className={busyClass("card", busy)} id="return" aria-label="Return on ad spend by source">
      <LoadingIndicator busy={busy} />
      <header className="card-header">
        <h2>Return by source</h2>
        <span className="muted">Sources without ad spend first, then paid sources by ROAS</span>
      </header>
      {data === null ? (
        <div className="skeleton chart-skeleton" />
      ) : rows.length === 0 ? (
        <p className="empty">No calls match these filters.</p>
      ) : (
        <div className="table-wrap">
          <table className="return-table">
            <thead>
              <tr>
                <th scope="col">Source</th>
                <th scope="col" className="num">
                  <span className="th-hint">
                    Est. spend <InfoHint text={SPEND_HINTS.spend} />
                  </span>
                </th>
                <th scope="col" className="num">
                  Revenue
                </th>
                <th scope="col">
                  <span className="th-hint">
                    ROAS <InfoHint text={SPEND_HINTS.roas} />
                  </span>
                </th>
                <th scope="col" className="num">
                  <span className="th-hint">
                    Ad cost / lead call <InfoHint text={SPEND_HINTS.costPerCall} />
                  </span>
                </th>
                <th scope="col" className="num">
                  <span className="th-hint">
                    Ad cost / booking <InfoHint text={SPEND_HINTS.costPerBooking} />
                  </span>
                </th>
              </tr>
            </thead>
            <tbody>
              {rows.map(({ row, paid, m }) => (
                <tr key={row.source_id} className={paid ? "" : "is-unpaid"}>
                  <th scope="row">
                    <span className="return-source">{row.source}</span>
                    <span className="return-channel">{row.channel.replace(/_/g, " ")}</span>
                  </th>
                  <td className="num">{formatUsd(m.spend)}</td>
                  <td className="num">{formatUsd(m.revenue)}</td>
                  <td>
                    {paid ? (
                      <span className="roas-cell">
                        <span className="roas-track" aria-hidden="true">
                          <span
                            className={m.roas !== null && m.roas < 1 ? "is-loss" : ""}
                            style={{ width: `${maxRoas && m.roas !== null ? (m.roas / maxRoas) * 100 : 0}%` }}
                          />
                        </span>
                        <span className="roas-value">{formatRoas(m.roas)}</span>
                      </span>
                    ) : (
                      <span className="no-spend">No ad spend</span>
                    )}
                  </td>
                  <td className="num">{paid ? formatUsd(m.costPerCall, true) : "—"}</td>
                  <td className="num">{paid ? formatUsd(m.costPerBooking, true) : "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
