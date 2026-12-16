import type { ReactNode } from "react";
import { delta } from "../period";
import type { Delta } from "../period";
import type { KpiSummary, SourceOutcomes } from "../types";
import { DeltaBadge } from "./DeltaBadge";

const money = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 0 });
const money2 = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", minimumFractionDigits: 2 });
const compact = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  notation: "compact",
  maximumFractionDigits: 1,
});
const TOP = 5;
const ARROWS = { up: "▲", down: "▼", flat: "■" } as const;

interface Props {
  summary: KpiSummary | null;
  delta: Delta | null | undefined;
  label: string | null;
  emptyText: string;
  rangeLabel: string;
  dates: string;
  sources: SourceOutcomes[] | null;
  priorSources: SourceOutcomes[] | null;
  children: ReactNode;
}

function TopSources({ sources, priorSources }: { sources: SourceOutcomes[]; priorSources: SourceOutcomes[] | null }) {
  const total = sources.reduce((sum, s) => sum + s.revenue, 0);
  const top = [...sources].sort((a, b) => b.revenue - a.revenue).slice(0, TOP);
  const max = top[0]?.revenue ?? 0;
  const prior = new Map((priorSources ?? []).map((s) => [s.source_id, s.revenue]));

  return (
    <section className="hero-sources" aria-label="Top sources by booked revenue">
      <header className="hero-sources-head">
        <span>Top sources by booked revenue</span>
        <span>Share · change</span>
      </header>
      {total === 0 ? (
        <p className="hero-sources-empty">No booked revenue in this range.</p>
      ) : (
        <ol>
          {top.map((s) => {
            const before = prior.get(s.source_id);
            const change = priorSources && before ? delta(s.revenue, before, "percent") : null;
            return (
              <li key={s.source_id}>
                <div className="hero-source-row">
                  <span className="hero-source-name" title={s.source}>
                    {s.source}
                  </span>
                  <span className="hero-source-value">{compact.format(s.revenue)}</span>
                </div>
                <div className="hero-source-row">
                  <span className="hero-source-track">
                    <span style={{ width: `${max ? (s.revenue / max) * 100 : 0}%` }} />
                  </span>
                  <span className="hero-source-share">{Math.round((s.revenue / total) * 100)}%</span>
                  <span className={`hero-source-delta ${change ? `is-${change.direction}` : ""}`}>
                    {change ? `${ARROWS[change.direction]} ${change.text}` : priorSources ? "new" : "—"}
                  </span>
                </div>
              </li>
            );
          })}
        </ol>
      )}
    </section>
  );
}

export function Hero({ summary, delta: change, label, emptyText, rangeLabel, dates, sources, priorSources, children }: Props) {
  return (
    <section className="hero" aria-label="Booked revenue">
      <div className="hero-bg" aria-hidden="true">
        <div className="hero-bubble hero-bubble-a" />
        <div className="hero-bubble hero-bubble-b" />
      </div>
      <div className="hero-main">
        <div className="hero-eyebrow">Booked revenue · {rangeLabel}</div>
        <div className="hero-value">{summary ? money.format(summary.revenue) : "—"}</div>
        <div className="hero-meta">
          <DeltaBadge delta={change} label={label} emptyText={emptyText} variant="hero" showLabel />
          {summary && <span>{money2.format(summary.revenue_per_call)} per call</span>}
        </div>
        <p className="hero-sub">{dates}</p>
      </div>
      {sources && sources.length > 0 && <TopSources sources={sources} priorSources={priorSources} />}
      <div className="hero-controls">{children}</div>
    </section>
  );
}
