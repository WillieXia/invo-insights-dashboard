import type { ReactNode } from "react";
import { delta } from "../period";
import type { Delta } from "../period";
import type { KpiSummary, BreakdownRow } from "../types";
import { formatRoas } from "../spend";
import { DeltaBadge } from "./DeltaBadge";
import { InfoHint } from "./InfoHint";
import { LoadingIndicator } from "./Loading";
import { AnimatedNumber } from "../motion";

const money = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 0 });
const money2 = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", minimumFractionDigits: 2 });
const compact = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  notation: "compact",
  maximumFractionDigits: 1,
});
const count = new Intl.NumberFormat("en-US");
const TOP = 5;
const ARROWS = { up: "▲", down: "▼", flat: "■" } as const;

interface Props {
  summary: KpiSummary | null;
  delta: Delta | null | undefined;
  label: string | null;
  emptyText: string;
  rangeLabel: string;
  dates: string;
  sources: BreakdownRow[] | null;
  priorSources: BreakdownRow[] | null;
  roasValid: boolean;
  busy: boolean;
  children: ReactNode;
}

function TopSources({
  sources,
  priorSources,
  roasValid,
  busy,
}: {
  sources: BreakdownRow[];
  priorSources: BreakdownRow[] | null;
  roasValid: boolean;
  busy: boolean;
}) {
  const total = sources.reduce((sum, s) => sum + s.revenue, 0);
  const top = sources.filter((s) => s.revenue > 0).sort((a, b) => b.revenue - a.revenue).slice(0, TOP);
  const max = top[0]?.revenue ?? 0;
  const prior = new Map((priorSources ?? []).map((s) => [s.key, s.revenue]));

  return (
    <section className={`hero-sources${busy ? " is-dim" : ""}`} aria-label="Top sources by booked revenue">
      <header className="hero-sources-head">
        <span>Top sources by booked revenue</span>
        <span>Share · change</span>
      </header>
      {total === 0 ? (
        <p className="hero-sources-empty">No booked revenue in this range.</p>
      ) : (
        <ol>
          {top.map((s) => {
            const before = prior.get(s.key);
            const change = priorSources && before ? delta(s.revenue, before, "percent") : null;
            return (
              <li key={s.key}>
                <div className="hero-source-row">
                  <span className="hero-source-name" title={s.label}>
                    {s.label}
                  </span>
                  <span className="hero-source-roas">{s.spend <= 0 ? "no spend" : roasValid ? `${formatRoas(s.revenue / s.spend)} ROAS` : "ROAS n/a"}</span>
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

export function Hero({
  summary,
  delta: change,
  label,
  emptyText,
  rangeLabel,
  dates,
  sources,
  priorSources,
  roasValid,
  busy,
  children,
}: Props) {
  return (
    <section className="hero" aria-label="Booked revenue">
      <div className="hero-bg" aria-hidden="true">
        <div className="hero-bubble hero-bubble-a" />
        <div className="hero-bubble hero-bubble-b" />
      </div>
      <div className={`hero-main${busy ? " is-dim" : ""}`}>
        <div className="hero-eyebrow">
          Booked revenue · {rangeLabel} <LoadingIndicator busy={busy} inline />
        </div>
        <div className="hero-value">{summary ? <AnimatedNumber text={money.format(summary.revenue)} /> : "—"}</div>
        <div className="hero-meta">
          <DeltaBadge delta={change} label={label} emptyText={emptyText} variant="hero" showLabel />
          {summary && (
            <span className="hero-per-call">
              {money2.format(summary.revenue_per_call)} booked revenue per call
              <InfoHint
                align="left"
                text={`Booked revenue (${money.format(summary.revenue)}) ÷ every call in this range (${count.format(summary.calls)}), answered or not, booked or not. Only booked calls carry revenue (${count.format(summary.booked)} here), so this is the average value one inbound call brings in.`}
              />
            </span>
          )}
        </div>
        <p className="hero-sub">{dates}</p>
      </div>
      {sources && sources.length > 0 && <TopSources sources={sources} priorSources={priorSources} roasValid={roasValid} busy={busy} />}
      <div className="hero-controls">{children}</div>
    </section>
  );
}
