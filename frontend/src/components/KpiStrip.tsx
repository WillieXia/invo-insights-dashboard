import type { Delta, DeltaKey } from "../period";
import type { KpiSummary } from "../types";
import { DeltaBadge } from "./DeltaBadge";

const number = new Intl.NumberFormat("en-US");
const percent = (value: number) => `${(value * 100).toFixed(1)}%`;

interface Props {
  summary: KpiSummary | null;
  deltas: Record<DeltaKey, Delta | null> | null;
  label: string | null;
  emptyText: string;
}

export function KpiStrip({ summary, deltas, label, emptyText }: Props) {
  const tiles: { key: DeltaKey; label: string; value: string; note: string; accent: string }[] = summary
    ? [
        {
          key: "calls",
          label: "Calls",
          value: number.format(summary.calls),
          note: `${number.format(summary.answered)} answered`,
          accent: "#0ea5e9",
        },
        {
          key: "answer_rate",
          label: "Answer rate",
          value: percent(summary.answer_rate),
          note: `${number.format(summary.calls - summary.answered)} unanswered`,
          accent: "#f59e0b",
        },
        {
          key: "booked",
          label: "Appointments booked",
          value: number.format(summary.booked),
          note: `${percent(summary.booking_rate)} of answered`,
          accent: "#10b981",
        },
        {
          key: "qualified_leads",
          label: "Qualified leads",
          value: number.format(summary.qualified_leads),
          note: "not yet booked",
          accent: "#8b5cf6",
        },
      ]
    : [];

  return (
    <section className="kpi-strip" aria-label="Key metrics">
      {summary === null
        ? Array.from({ length: 4 }, (_, i) => <div key={i} className="kpi skeleton" />)
        : tiles.map((t) => (
            <div key={t.key} className="kpi">
              <div className="kpi-head">
                <span className="kpi-icon" style={{ color: t.accent }} aria-hidden="true" />
                <span className="kpi-label">{t.label}</span>
              </div>
              <div className="kpi-row">
                <span className="kpi-value">{t.value}</span>
                <DeltaBadge delta={deltas ? deltas[t.key] : undefined} label={label} emptyText={emptyText} />
              </div>
              <div className="kpi-note">{t.note}</div>
            </div>
          ))}
    </section>
  );
}
