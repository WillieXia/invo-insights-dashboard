import { createContext, useContext } from "react";

export const BusyContext = createContext(false);

export function useBusy(): boolean {
  return useContext(BusyContext);
}

export function busyClass(base: string, busy: boolean): string {
  return `${base} busy-host${busy ? " is-busy" : ""}`;
}

export function LoadingIndicator({ busy, inline = false }: { busy: boolean; inline?: boolean }) {
  if (!busy) return null;
  return (
    <div className={`loading-indicator${inline ? " is-inline" : ""}`} role="status">
      <span className="spinner" aria-hidden="true" />
      Loading
    </div>
  );
}
