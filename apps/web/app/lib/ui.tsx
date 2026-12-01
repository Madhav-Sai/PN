import type { ReactNode } from "react";

export function Status({ value }: { value: string }) {
  return <span data-status={value} className={`status status-${value}`}>{value.replace("_", " ")}</span>;
}

export function Notice({ kind, children }: { kind: "error" | "info"; children: ReactNode }) {
  return (
    <p role={kind === "error" ? "alert" : "status"} className={`notice notice-${kind}`}>
      {children}
    </p>
  );
}

export function withOrg(path: string, org: string): string {
  return `${path}?org=${encodeURIComponent(org)}`;
}
