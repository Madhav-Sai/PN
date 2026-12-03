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

/** Local time for reading, UTC on hover and for machines. */
export function When({ value }: { value: string | null | undefined }) {
  if (!value) return <span>—</span>;
  const date = new Date(value);
  return (
    <time dateTime={date.toISOString()} title={`${date.toISOString().replace(".000Z", "Z")} UTC`}>
      {date.toLocaleString()}
    </time>
  );
}

/** Scope state in words first; colour only repeats what the text says. */
export function ScopeBadge({
  inForce,
  until,
  latest,
  latestStatus,
}: {
  inForce: number | null;
  until: string | null;
  latest: number | null;
  latestStatus: string | null;
}) {
  if (inForce !== null) {
    return (
      <span className="scope scope-active" data-scope="active">
        Authorized: revision {inForce} in force until <When value={until} />
        {latest !== null && latest !== inForce && latestStatus === "draft" ? ` (draft r${latest} pending)` : ""}
      </span>
    );
  }
  if (latestStatus === "draft") {
    return (
      <span className="scope scope-draft" data-scope="draft">
        Draft only: revision {latest} is not approved, nothing is authorized
      </span>
    );
  }
  return (
    <span className="scope scope-none" data-scope="none">
      {latest === null ? "No scope yet" : "Not authorized (revoked, expired or stopped)"}
    </span>
  );
}

export function size(bytes: number): string {
  if (bytes < 1024) return `${bytes} bytes`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}
