import type { Delta } from "../period";

const ARROWS = { up: "▲", down: "▼", flat: "■" } as const;

interface Props {
  delta: Delta | null | undefined;
  label: string | null;
  variant?: "plain" | "hero";
  showLabel?: boolean;
}

export function DeltaBadge({ delta, label, variant = "plain", showLabel = false }: Props) {
  if (delta === undefined) return null;
  if (delta === null || label === null) {
    return <span className={`delta delta-${variant} delta-none`}>No prior data</span>;
  }
  return (
    <span className={`delta delta-${variant} delta-${delta.direction}`} title={`${delta.text} ${label}`}>
      <span aria-hidden="true">{ARROWS[delta.direction]}</span> {delta.text}
      <span className={showLabel ? "delta-basis" : "sr-only"}> {label}</span>
    </span>
  );
}
