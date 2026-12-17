import type { ReactNode } from "react";
import { LoadingIndicator, busyClass, useBusy } from "../Loading";

interface Props {
  title: string;
  question: string;
  takeaway?: string | null;
  loading?: boolean;
  empty?: boolean;
  emptyText?: string;
  wide?: boolean;
  actions?: ReactNode;
  children: ReactNode;
}

export function InsightCard({ title, question, takeaway, loading, empty, emptyText, wide, actions, children }: Props) {
  const busy = useBusy();
  return (
    <section className={busyClass(`card insight-card${wide ? " is-wide" : ""}`, busy)} aria-label={title}>
      <LoadingIndicator busy={busy} />
      <header className="card-header insight-head">
        <div>
          <h2>{title}</h2>
          <p className="insight-question">{question}</p>
        </div>
        {actions}
      </header>
      {loading ? (
        <div className="skeleton chart-skeleton" />
      ) : empty ? (
        <p className="empty">{emptyText ?? "No calls match these filters."}</p>
      ) : (
        <>
          {children}
          {takeaway && <p className="insight-takeaway">{takeaway}</p>}
        </>
      )}
    </section>
  );
}

export const AXIS = { fontSize: 11, fill: "#5f7f7a" } as const;
export const GRID = "#e3efed";
export const count = new Intl.NumberFormat("en-US");
export const money = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 0 });
export const pct = (v: number | null, digits = 0) => (v === null ? "n/a" : `${(v * 100).toFixed(digits)}%`);
