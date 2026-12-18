import type { Delta, DeltaKey } from "../period";
import type { Granularity, KpiSummary, SeriesPoint, BreakdownRow } from "../types";
import { DeltaBadge } from "./DeltaBadge";
import { LoadingIndicator, busyClass } from "./Loading";
import { AnimatedNumber } from "../motion";
import { SourceBreakdown, rankedSourceIds } from "./SourceBreakdown";
import { SourceTrend } from "./SourceTrend";
import type { SourceMetric } from "./SourceTrend";

const number = new Intl.NumberFormat("en-US");
const percent = (value: number) => `${(value * 100).toFixed(1)}%`;

interface Props {
  summary: KpiSummary | null;
  deltas: Record<DeltaKey, Delta | null> | null;
  label: string | null;
  emptyText: string;
  sources: BreakdownRow[] | null;
  history: SeriesPoint[] | null;
  granularity: Granularity;
  open: SourceMetric | null;
  onOpen: (key: SourceMetric | null) => void;
  busy: boolean;
  historyBusy: boolean;
}

interface Step {
  key: SourceMetric;
  title: string;
  value: number;
  countDelta: DeltaKey;
  accent: string;
  rate?: { text: string; delta?: DeltaKey };
  note: string;
  link: "→" | "or" | null;
  goal?: boolean;
}

export function FunnelStrip({
  summary,
  deltas,
  label,
  emptyText,
  sources,
  history,
  granularity,
  open,
  onOpen,
  busy,
  historyBusy,
}: Props) {
  const badge = (key: DeltaKey) => (
    <DeltaBadge delta={deltas ? deltas[key] : undefined} label={label} emptyText={emptyText} />
  );

  if (summary === null) {
    return (
      <section className={busyClass("funnel", busy)} aria-label="Call funnel">
        <LoadingIndicator busy={busy} />
        {Array.from({ length: 4 }, (_, i) => (
          <div key={i} className="funnel-step skeleton" />
        ))}
      </section>
    );
  }

  const qualifiedRate = summary.answered ? summary.qualified_leads / summary.answered : 0;
  const steps: Step[] = [
    {
      key: "calls",
      title: "Calls received",
      value: summary.calls,
      countDelta: "calls",
      accent: "#0ea5e9",
      note: "every inbound call in this range",
      link: null,
    },
    {
      key: "answered",
      title: "Answered",
      value: summary.answered,
      countDelta: "answered",
      accent: "#f59e0b",
      rate: { text: `${percent(summary.answer_rate)} answer rate`, delta: "answer_rate" },
      note: `${number.format(summary.calls - summary.answered)} missed or unanswered`,
      link: "→",
    },
    {
      key: "booked",
      title: "Appointments booked",
      value: summary.booked,
      countDelta: "booked",
      accent: "#10b981",
      rate: { text: `${percent(summary.booking_rate)} of answered`, delta: "booking_rate" },
      note: "the goal: booked on the call",
      link: "→",
      goal: true,
    },
    {
      key: "qualified_lead",
      title: "Qualified, not booked",
      value: summary.qualified_leads,
      countDelta: "qualified_leads",
      accent: "#0284c7",
      rate: { text: `${percent(qualifiedRate)} of answered` },
      note: "good fit, needs a follow-up call",
      link: "or",
      goal: true,
    },
  ];
  const current = steps.find((s) => s.key === open) ?? null;

  return (
    <>
      <section
        className={busyClass("funnel", busy)}
        aria-label="Call funnel: calls received, answered, then booked or qualified"
      >
        <LoadingIndicator busy={busy} />
        {steps.map((s, i) => (
          <div
            key={s.key}
            className={`funnel-step kpi-expandable${open === s.key ? " is-open" : ""}${s.goal ? " is-goal" : ""}`}
            style={{ ["--step-accent" as string]: s.accent, ["--i" as string]: i }}
          >
            {s.link && (
              <span className={`funnel-arrow${s.link === "or" ? " is-or" : ""}`} aria-hidden="true">
                {s.link}
              </span>
            )}
            <button
              type="button"
              className="kpi-toggle"
              aria-expanded={open === s.key}
              aria-controls="funnel-history"
              onClick={() => onOpen(open === s.key ? null : s.key)}
            >
              <span className="sr-only">
                {open === s.key ? "Hide" : "Show"} {s.title} by source
              </span>
            </button>
            <div className="funnel-head">
              <span className="funnel-index">{i + 1}</span>
              <span className="funnel-title">{s.title}</span>
            </div>
            <div className="funnel-row">
              <span className="funnel-value">
                <AnimatedNumber text={number.format(s.value)} />
              </span>
              {badge(s.countDelta)}
            </div>
            {s.rate && (
              <div className="funnel-rate">
                <span>{s.rate.text}</span>
                {s.rate.delta && badge(s.rate.delta)}
              </div>
            )}
            <div className="funnel-note">
              <span>{s.note}</span>
              <span className="kpi-more" aria-hidden="true">
                {open === s.key ? "Hide sources ▴" : "By source ▾"}
              </span>
            </div>
          </div>
        ))}
      </section>
      {current && (
        <section
          className={busyClass("funnel-detail", busy || historyBusy)}
          id="funnel-history"
          aria-label={`${current.title} by source`}
        >
          <LoadingIndicator busy={busy || historyBusy} />
          <header className="funnel-detail-head">
            <h2>{current.title} by source</h2>
            <button type="button" className="history-close" onClick={() => onOpen(null)}>
              Close
            </button>
          </header>
          <div className="funnel-detail-grid">
            <SourceBreakdown metric={current.key} rows={sources} title={current.title} />
            <SourceTrend metric={current.key} rows={history} granularity={granularity} order={rankedSourceIds(sources, current.key)} />
          </div>
        </section>
      )}
    </>
  );
}
