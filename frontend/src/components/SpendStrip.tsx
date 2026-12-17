import type { Delta } from "../period";
import { SPEND_HINTS, formatRoas, formatUsd } from "../spend";
import type { SpendKey, SpendMetrics, Validity } from "../spend";
import type { Granularity, HistoryPoint } from "../types";
import { MetricStrip } from "./MetricStrip";
import type { MetricTile } from "./MetricStrip";

const number = new Intl.NumberFormat("en-US");

interface Props {
  metrics: SpendMetrics | null;
  deltas: Record<SpendKey, Delta | null> | null;
  label: string | null;
  emptyText: string;
  filtered: boolean;
  officeShare: boolean;
  history: HistoryPoint[] | null;
  granularity: Granularity;
  valid: Validity;
  busy: boolean;
  historyBusy: boolean;
}

const ratio = (part: number, whole: number) => (whole > 0 ? part / whole : null);

export function SpendStrip({
  metrics,
  deltas,
  label,
  emptyText,
  filtered,
  officeShare,
  history,
  valid,
  granularity,
  busy,
  historyBusy,
}: Props) {
  const unavailable = filtered ? "Clear the outcome filter" : "No paid calls";
  const delta = (key: SpendKey) => (deltas ? deltas[key] : undefined);
  const empty = (value: number | null) => (value === null ? "" : emptyText);
  const tiles: MetricTile[] | null = metrics
    ? [
        {
          key: "spend",
          label: "Est. ad spend (budget-based)",
          value: formatUsd(metrics.spend),
          note: officeShare ? "selected offices' share of budget" : "daily budget × active time",
          hint: SPEND_HINTS.spend,
          accent: "#0d9488",
          delta: delta("spend"),
          emptyText: empty(metrics.spend),
          series: (d) => d.spend,
          format: (v) => formatUsd(v),
        },
        {
          key: "costPerCall",
          label: "Ad cost per lead call",
          value: formatUsd(metrics.costPerCall, true),
          note: metrics.costPerCall === null ? unavailable : `${number.format(metrics.calls)} lead calls`,
          hint: SPEND_HINTS.costPerCall,
          accent: "#6366f1",
          invert: true,
          delta: delta("costPerCall"),
          emptyText: empty(metrics.costPerCall),
          series: (d) => (valid.perCall ? ratio(d.spend, d.paid_calls) : null),
          format: (v) => formatUsd(v, true),
        },
        {
          key: "costPerBooking",
          label: "Ad cost per booking",
          value: formatUsd(metrics.costPerBooking, true),
          note: metrics.costPerBooking === null ? unavailable : `${number.format(metrics.booked)} paid bookings`,
          hint: SPEND_HINTS.costPerBooking,
          accent: "#ec4899",
          invert: true,
          delta: delta("costPerBooking"),
          emptyText: empty(metrics.costPerBooking),
          series: (d) => (valid.perBooking ? ratio(d.spend, d.paid_booked) : null),
          format: (v) => formatUsd(v),
        },
        {
          key: "roas",
          label: "Return on ad spend",
          value: formatRoas(metrics.roas),
          note: metrics.roas === null ? unavailable : `${formatUsd(metrics.revenue)} paid revenue`,
          hint: SPEND_HINTS.roas,
          accent: "#f97316",
          delta: delta("roas"),
          emptyText: empty(metrics.roas),
          series: (d) => (valid.perBooking ? ratio(d.paid_revenue, d.spend) : null),
          format: (v) => formatRoas(v),
        },
      ]
    : null;

  return (
    <section className="spend-block" id="spend" aria-label="Ad spend and return">
      <header className="section-head">
        <h2>Ad spend &amp; return</h2>
        <span className="muted">
          Estimated from campaign budgets · paid sources only · organic and unattributed calls carry no spend
        </span>
      </header>
      <MetricStrip
        id="spend"
        tiles={tiles}
        label={label}
        history={history}
        granularity={granularity}
        busy={busy}
        historyBusy={historyBusy}
      />
    </section>
  );
}
