import { Bar, BarChart, CartesianGrid, LabelList, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { DAYS_LABELS, rate, toShares } from "../../insights";
import type { CallerSegment, CountBucket, Followup } from "../../types";
import { CHART_MS } from "../../motion";
import { AXIS, GRID, InsightCard, count, money, pct } from "./InsightCard";

interface Stage {
  label: string;
  value: number;
  color: string;
}

function StageBars({ stages, total }: { stages: Stage[]; total: number }) {
  return (
    <ul className="stage-bars">
      {stages.map((s) => (
        <li key={s.label}>
          <span className="stage-label">{s.label}</span>
          <span className="stage-track">
            <span style={{ width: `${total ? (s.value / total) * 100 : 0}%`, background: s.color }} />
          </span>
          <span className="stage-value">
            {count.format(s.value)} <em>{pct(rate(s.value, total))}</em>
          </span>
        </li>
      ))}
    </ul>
  );
}

export function MissedRecovery({ data }: { data: Followup | null }) {
  const total = data?.total ?? 0;
  return (
    <InsightCard
      title="Missed-call recovery"
      question="Do callers whose call was missed try again, and do they book?"
      takeaway={
        data && total
          ? `${pct(rate(data.callback_7d, total))} called back within 7 days and ${pct(rate(data.booked_7d, total))} booked in that time, so a prompt callback has something to recover.`
          : null
      }
      journey
      loading={data === null}
      empty={total === 0}
      emptyText="No missed calls with a full 7 days of follow-up in this range (an outcome filter, or a range ending within the last week, can leave none)."
    >
      {data && (
        <StageBars
          total={total}
          stages={[
            { label: "Missed calls", value: total, color: "#94a3b8" },
            { label: "Called again within 24 hours", value: data.callback_24h, color: "#0ea5e9" },
            { label: "Called again within 7 days", value: data.callback_7d, color: "#0284c7" },
            { label: "Booked within 7 days", value: data.booked_7d, color: "#0d9488" },
          ]}
        />
      )}
    </InsightCard>
  );
}

export function VoicemailFollowup({ data }: { data: Followup | null }) {
  const total = data?.total ?? 0;
  return (
    <InsightCard
      title="Voicemail follow-up"
      question="What happens after a caller leaves a voicemail?"
      takeaway={data && total ? `${pct(rate(data.booked_7d, total))} of voicemails turned into a booking within 7 days; ${pct(rate(total - data.callback_7d, total))} never called again.` : null}
      journey
      loading={data === null}
      empty={total === 0}
      emptyText="No voicemails with a full 7 days of follow-up in this range (an outcome filter, or a range ending within the last week, can leave none)."
    >
      {data && (
        <StageBars
          total={total}
          stages={[
            { label: "Left a voicemail", value: total, color: "#f59e0b" },
            { label: "Called again within 7 days", value: data.callback_7d, color: "#0ea5e9" },
            { label: "Booked within 7 days", value: data.booked_7d, color: "#0d9488" },
            { label: "Did not call again", value: total - data.callback_7d, color: "#f43f5e" },
          ]}
        />
      )}
    </InsightCard>
  );
}

export function CallsToBook({ data }: { data: CountBucket[] | null }) {
  const rows = toShares(
    [1, 2, 3, 4, 5].map((k) => ({
      label: k === 5 ? "5+ calls" : k === 1 ? "1 call" : `${k} calls`,
      count: data?.find((d) => d.key === k)?.count ?? 0,
    })),
  );
  const total = rows.reduce((a, r) => a + r.count, 0);
  const multi = total - rows[0].count;
  return (
    <InsightCard
      title="Calls needed to book"
      question="How many calls does a booking caller make, including that one?"
      takeaway={total ? `${pct(rate(multi, total))} of booking callers needed two or more calls (counted over their full history).` : null}
      journey
      loading={data === null}
      empty={total === 0}
    >
      <ResponsiveContainer width="100%" height={230}>
        <BarChart data={rows} margin={{ top: 18, right: 12, bottom: 0, left: 0 }}>
          <CartesianGrid vertical={false} stroke={GRID} />
          <XAxis dataKey="label" tick={AXIS} axisLine={false} tickLine={false} />
          <YAxis tickFormatter={(v: number) => `${Math.round(v * 100)}%`} tick={AXIS} axisLine={false} tickLine={false} width={44} />
          <Tooltip formatter={(v, _n, item) => [`${pct(Number(v), 1)} (${count.format(Number(item?.payload?.count ?? 0))} callers)`, "Share"]} />
          <Bar dataKey="share" fill="#0d9488" radius={[6, 6, 0, 0]} animationDuration={CHART_MS} animationEasing="ease-out">
            <LabelList dataKey="share" position="top" formatter={(v) => pct(Number(v))} fontSize={11} fill="#0f3d3a" />
          </Bar>
        </BarChart>
      </ResponsiveContainer>
      <p className="insight-legend">Each bar is a share of all booking callers; the bars add up to 100%.</p>
    </InsightCard>
  );
}

export function DaysToBook({ data }: { data: CountBucket[] | null }) {
  const rows = toShares(DAYS_LABELS.map((label, k) => ({ label, count: data?.find((d) => d.key === k)?.count ?? 0 })));
  const total = rows.reduce((a, r) => a + r.count, 0);
  return (
    <InsightCard
      title="Days from first call to booking"
      question="How long from a caller's first-ever call to their booking?"
      takeaway={total ? `${pct(rate(rows[0].count, total))} book on their first day; ${pct(rate(rows[10].count + rows[9].count, total))} take more than two weeks.` : null}
      journey
      loading={data === null}
      empty={total === 0}
    >
      <ResponsiveContainer width="100%" height={230}>
        <BarChart data={rows} margin={{ top: 18, right: 12, bottom: 0, left: 0 }}>
          <CartesianGrid vertical={false} stroke={GRID} />
          <XAxis dataKey="label" tick={AXIS} axisLine={false} tickLine={false} interval={0} />
          <YAxis tickFormatter={(v: number) => `${Math.round(v * 100)}%`} tick={AXIS} axisLine={false} tickLine={false} width={44} />
          <Tooltip formatter={(v, _n, item) => [`${pct(Number(v), 1)} (${count.format(Number(item?.payload?.count ?? 0))} callers)`, "Share"]} />
          <Bar dataKey="share" fill="#0d9488" radius={[6, 6, 0, 0]} animationDuration={CHART_MS} animationEasing="ease-out">
            <LabelList dataKey="share" position="top" formatter={(v) => pct(Number(v))} fontSize={11} fill="#0f3d3a" />
          </Bar>
        </BarChart>
      </ResponsiveContainer>
      <p className="insight-legend">Each bar is a share of all booking callers; the bars add up to 100%.</p>
    </InsightCard>
  );
}

export function NewVsReturning({ data }: { data: CallerSegment[] | null }) {
  const get = (returning: boolean) => data?.find((s) => s.is_returning === returning) ?? { is_returning: returning, calls: 0, booked: 0, revenue: 0 };
  const fresh = get(false);
  const back = get(true);
  const total = fresh.calls + back.calls;
  const rows = [
    { label: "Booking rate", a: rate(fresh.booked, fresh.calls), b: rate(back.booked, back.calls), fmt: (v: number) => pct(v, 1) },
    { label: "Average booking", a: rate(fresh.revenue, fresh.booked), b: rate(back.revenue, back.booked), fmt: (v: number) => money.format(v) },
    { label: "Share of answered calls", a: rate(fresh.calls, total), b: rate(back.calls, total), fmt: (v: number) => pct(v) },
  ];
  return (
    <InsightCard
      title="New vs returning callers"
      question="Do callers who have phoned before book more? (answered calls)"
      takeaway={
        fresh.calls && back.calls
          ? `Returning callers book ${pct(rate(back.booked, back.calls), 1)} of the time versus ${pct(rate(fresh.booked, fresh.calls), 1)} for new callers.`
          : null
      }
      wide
      journey
      loading={data === null}
      empty={total === 0}
    >
      <div className="segment-compare">
        <div className="segment-legend">
          <span><i style={{ background: "#94a3b8" }} /> New caller ({count.format(fresh.calls)})</span>
          <span><i style={{ background: "#0d9488" }} /> Returning ({count.format(back.calls)})</span>
        </div>
        {rows.map((r) => {
          const top = Math.max(r.a ?? 0, r.b ?? 0, 1e-9);
          return (
            <div key={r.label} className="segment-row">
              <span className="segment-name">{r.label}</span>
              {[
                { v: r.a, c: "#94a3b8" },
                { v: r.b, c: "#0d9488" },
              ].map((x) => (
                <span key={x.c} className="segment-bar">
                  <span style={{ width: `${((x.v ?? 0) / top) * 100}%`, background: x.c }} />
                  <em>{x.v === null ? "n/a" : r.fmt(x.v)}</em>
                </span>
              ))}
            </div>
          );
        })}
      </div>
    </InsightCard>
  );
}
