import { useEffect, useMemo, useState } from "react";
import { api } from "../api";
import type { Filters, Insights } from "../types";
import { AgentBoard } from "./insights/AgentBoard";
import { AnswerHeatmap } from "./insights/AnswerHeatmap";
import { KeyFindings } from "./insights/KeyFindings";
import { QualifiedPool, ValueDistribution } from "./insights/BookingValue";
import { CallsToBook, DaysToBook, MissedRecovery, NewVsReturning, VoicemailFollowup } from "./insights/CallerJourneys";
import { BookingRateByLength, DurationByOutcome } from "./insights/DurationCharts";
import { InsightStatus } from "./insights/InsightCard";
import { SourceQualityMap } from "./insights/SourceQualityMap";
import { BusyContext } from "./Loading";

interface Props {
  filters: Filters | null;
  refreshTick: number;
}

const SECTIONS = [
  { id: "value", title: "Booking value", blurb: "What a booking is worth, and what is left on the table." },
  { id: "when", title: "When calls come in", blurb: "Where in the week the clinic answers, and where it loses calls." },
  { id: "call-length", title: "Call length", blurb: "Does how long a call lasts tell us anything about how it ends?" },
  { id: "callers", title: "Callers over time", blurb: "Follow callers across calls: recovery, repeat behaviour, and what leads to a booking." },
  { id: "who", title: "Sources and agents", blurb: "Which marketing sources and which people convert best." },
] as const;

type SectionId = (typeof SECTIONS)[number]["id"];

function Group({ id, children }: { id: SectionId; children: React.ReactNode }) {
  const index = SECTIONS.findIndex((s) => s.id === id);
  const section = SECTIONS[index];
  return (
    <section className="insight-group" id={id} aria-label={section.title}>
      <header className="insight-group-head">
        <span className="insight-group-index" aria-hidden="true">
          {index + 1}
        </span>
        <div>
          <h2>{section.title}</h2>
          <p>{section.blurb}</p>
        </div>
      </header>
      <div className="insight-grid">{children}</div>
    </section>
  );
}

export function InsightsView({ filters, refreshTick }: Props) {
  const key = filters ? JSON.stringify(filters) : null;
  const [loaded, setLoaded] = useState<{ key: string; data: Insights } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  useEffect(() => {
    if (key === null) return;
    const requested = JSON.parse(key) as Filters;
    if (!requested.from || !requested.to) return;
    const controller = new AbortController();
    setError(null);
    setPending(true);
    api
      .insights(requested, controller.signal)
      .then((data) => {
        setLoaded({ key, data });
        setPending(false);
      })
      .catch((e: Error) => {
        if (e.name === "AbortError") return;
        setError(e.message);
        setPending(false);
      });
    return () => {
      controller.abort();
      setPending(false);
    };
  }, [key, refreshTick]);

  const data = loaded && loaded.key === key ? loaded.data : null;
  const busy = pending || (data === null && error === null);
  const hasOutcomeFilter = (filters?.outcomes.length ?? 0) > 0;
  const estimated = data?.estimated ?? false;
  const journeyUpdating = data?.journey_status === "updating";
  const status = useMemo(() => ({ estimated, journeyUpdating }), [estimated, journeyUpdating]);

  return (
    <BusyContext.Provider value={busy}>
    <InsightStatus.Provider value={status}>
    <div className="insights">
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {hasOutcomeFilter && (
        <p className="pseudo-banner" role="status">
          An outcome filter is on, so charts that need other outcomes (missed calls, voicemails, qualified leads) will look empty.
        </p>
      )}
      <KeyFindings data={data} />
      <nav className="insight-nav" aria-label="Jump to a section">
        {SECTIONS.map((section, i) => (
          <a key={section.id} href={`#${section.id}`}>
            <span>{i + 1}</span>
            {section.title}
          </a>
        ))}
      </nav>
      <Group id="value">
        <ValueDistribution bins={data?.value_bins ?? null} stats={data?.value_stats ?? null} />
        <QualifiedPool sources={data?.sources ?? null} />
      </Group>
      <Group id="when">
        <AnswerHeatmap cells={data?.heatmap ?? null} />
      </Group>
      <Group id="call-length">
        <DurationByOutcome data={data?.duration ?? null} />
        <BookingRateByLength bands={data?.duration_bands ?? null} />
      </Group>
      <Group id="callers">
        <MissedRecovery data={data?.missed ?? null} />
        <VoicemailFollowup data={data?.voicemail ?? null} />
        <CallsToBook data={data?.calls_to_book ?? null} />
        <DaysToBook data={data?.days_to_book ?? null} />
        <NewVsReturning data={data?.segments ?? null} />
      </Group>
      <Group id="who">
        <SourceQualityMap sources={data?.sources ?? null} />
        <AgentBoard agents={data?.agents ?? null} />
      </Group>
    </div>
    </InsightStatus.Provider>
    </BusyContext.Provider>
  );
}
