import type { KpiSummary } from "../types";

const number = new Intl.NumberFormat("en-US");
const money = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 0 });
const money2 = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", minimumFractionDigits: 2 });
const percent = (value: number) => `${(value * 100).toFixed(1)}%`;

export function KpiStrip({ summary }: { summary: KpiSummary | null }) {
  const tiles = summary
    ? [
        { label: "Calls", value: number.format(summary.calls), note: `${number.format(summary.answered)} answered` },
        { label: "Answer rate", value: percent(summary.answer_rate), note: `${number.format(summary.calls - summary.answered)} unanswered` },
        { label: "Appointments booked", value: number.format(summary.booked), note: `${percent(summary.booking_rate)} of answered` },
        { label: "Qualified leads", value: number.format(summary.qualified_leads), note: "not yet booked" },
        { label: "Booked revenue", value: money.format(summary.revenue), note: `${money2.format(summary.revenue_per_call)} per call` },
      ]
    : [];

  return (
    <section className="kpi-strip" aria-label="Key metrics">
      {summary === null
        ? Array.from({ length: 5 }, (_, i) => <div key={i} className="kpi skeleton" />)
        : tiles.map((t) => (
            <div key={t.label} className="kpi">
              <div className="kpi-label">{t.label}</div>
              <div className="kpi-value">{t.value}</div>
              <div className="kpi-note">{t.note}</div>
            </div>
          ))}
    </section>
  );
}
