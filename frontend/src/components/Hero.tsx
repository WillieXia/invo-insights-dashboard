import type { ReactNode } from "react";
import { Area, AreaChart, ResponsiveContainer } from "recharts";
import type { Delta } from "../period";
import type { KpiSummary, VolumePoint } from "../types";
import { DeltaBadge } from "./DeltaBadge";

const money = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 0 });
const money2 = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", minimumFractionDigits: 2 });

interface Props {
  summary: KpiSummary | null;
  delta: Delta | null | undefined;
  label: string | null;
  emptyText: string;
  rangeLabel: string;
  dates: string;
  volume: VolumePoint[] | null;
  children: ReactNode;
}

export function Hero({ summary, delta, label, emptyText, rangeLabel, dates, volume, children }: Props) {
  return (
    <section className="hero" aria-label="Booked revenue">
      <div className="hero-bubble hero-bubble-a" aria-hidden="true" />
      <div className="hero-bubble hero-bubble-b" aria-hidden="true" />
      <div className="hero-main">
        <div className="hero-eyebrow">Booked revenue · {rangeLabel}</div>
        <div className="hero-value">{summary ? money.format(summary.revenue) : "—"}</div>
        <div className="hero-meta">
          <DeltaBadge delta={delta} label={label} emptyText={emptyText} variant="hero" showLabel />
          {summary && <span>{money2.format(summary.revenue_per_call)} per call</span>}
        </div>
        <p className="hero-sub">{dates}</p>
      </div>
      {volume && volume.length > 1 && (
        <figure className="hero-chart" aria-label="Bookings trend">
          <ResponsiveContainer width="100%" height="100%">
            <AreaChart data={volume} margin={{ top: 8, right: 0, bottom: 0, left: 0 }}>
              <defs>
                <linearGradient id="heroFill" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0" stopColor="#ffffff" stopOpacity={0.4} />
                  <stop offset="1" stopColor="#ffffff" stopOpacity={0} />
                </linearGradient>
              </defs>
              <Area
                type="monotone"
                dataKey="booked"
                stroke="#ffffff"
                strokeWidth={3}
                fill="url(#heroFill)"
                isAnimationActive={false}
              />
            </AreaChart>
          </ResponsiveContainer>
          <figcaption>Bookings trend</figcaption>
        </figure>
      )}
      <div className="hero-controls">{children}</div>
    </section>
  );
}
