import { type ReactNode, createContext, useContext } from "react";
import { LoadingIndicator, busyClass, useBusy } from "../Loading";

export const InsightStatus = createContext({ estimated: false, journeyUpdating: false });

interface Props {
  title: string;
  question: string;
  takeaway?: string | null;
  loading?: boolean;
  empty?: boolean;
  emptyText?: string;
  wide?: boolean;
  estimated?: boolean;
  journey?: boolean;
  actions?: ReactNode;
  children: ReactNode;
}

export function InsightCard({ title, question, takeaway, loading, empty, emptyText, wide, estimated, journey, actions, children }: Props) {
  const busy = useBusy();
  const status = useContext(InsightStatus);
  const updating = journey && status.journeyUpdating;
  return (
    <section className={busyClass(`card insight-card${wide ? " is-wide" : ""}`, busy)} aria-label={title}>
      <LoadingIndicator busy={busy} />
      <header className="card-header insight-head">
        <div>
          <h2>
            {title}
            {estimated && status.estimated && (
              <span className="estimate-tag" title="Ranges over 30 days read daily rollups, so medians and percentiles here are estimated within one bucket: 5 to 30 seconds of call time, or $25 of booking value. Values of 15 minutes or more show as 15 minutes, and booking values of $1,000 or more show as $1,000.">
                ≈ estimated
              </span>
            )}
          </h2>
          <p className="insight-question">{question}</p>
        </div>
        {actions}
      </header>
      {updating ? (
        <p className="empty" role="status">
          Caller history is being rebuilt after a data change. These numbers come back after the next load.
        </p>
      ) : loading ? (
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
