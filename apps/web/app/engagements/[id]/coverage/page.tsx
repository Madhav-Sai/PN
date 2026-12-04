"use client";

import { useParams } from "next/navigation";
import { useEffect, useState } from "react";

import { ApiError, api } from "../../../lib/api";
import { useSession } from "../../../lib/session";
import type { CoverageBlock } from "../../../lib/types";
import { Notice } from "../../../lib/ui";

type Limit = {
  id: string;
  check_id: string;
  title: string;
  category: string;
  asset_id: string | null;
  status: "blocked" | "partial" | "inconclusive" | "not_applicable_unapproved";
  rationale: string | null;
  limitation: string;
};

type Report = {
  checks: CoverageBlock;
  by_category: Record<string, CoverageBlock>;
  in_scope_assets: number;
  assessed_assets: number;
  asset_completion: string;
  catalog: string;
  na_awaiting_approval: number;
  excluded: { out_of_scope_assets: number; other_catalog_versions: number };
  limits: Limit[];
  limits_truncated: boolean;
};

// Columns of the matrix, in the server's status names. Every number shown is the
// server's; this page adds nothing up and draws no progress bars.
const COLUMNS = [
  ["pass", "Pass"],
  ["fail", "Fail"],
  ["partial", "Partial"],
  ["inconclusive", "Inconclusive"],
  ["blocked", "Blocked"],
  ["pending", "Not assessed"],
  ["not_applicable", "Not applicable"],
] as const;

const LIMIT_STATUS: Record<Limit["status"], string> = {
  blocked: "Blocked",
  partial: "Partial",
  inconclusive: "Inconclusive",
  not_applicable_unapproved: "Not applicable, awaiting reviewer approval",
};

function completion(value: string): string {
  return value === "N/A" ? "N/A (nothing applicable)" : value;
}

function Row({ name, block, total = false }: { name: string; block: CoverageBlock; total?: boolean }) {
  const Cell = total ? "th" : "td";
  return (
    <tr data-category={name}>
      <th scope="row">{name}</th>
      {COLUMNS.map(([key]) => (
        <Cell key={key} data-status={key}>
          {block.by_status[key] ?? 0}
        </Cell>
      ))}
      <Cell data-applicable>{block.applicable}</Cell>
      <Cell data-completion>{completion(block.completion)}</Cell>
    </tr>
  );
}

export default function CoveragePage() {
  const { id } = useParams<{ id: string }>();
  const session = useSession();
  const org = session.state === "ready" ? session.current : null;
  const [report, setReport] = useState<Report | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!org) return;
    api<Report>(`/v1/engagements/${id}/coverage`, org.id)
      .then(setReport)
      .catch((failure) => setError(failure instanceof ApiError ? failure.message : "Could not load coverage"));
  }, [id, org]);

  if (!org) return null;
  if (error) return <Notice kind="error">{error}</Notice>;
  if (!report) return <p>Loading…</p>;
  const checks = report.checks;
  return (
    <div className="page">
      <h1>Coverage</h1>
      <p>
        <strong data-testid="completion">{checks.completion}</strong> of applicable checks assessed:{" "}
        <span data-testid="assessed">
          {checks.assessed} of {checks.applicable}
        </span>{" "}
        (catalog {report.catalog}).
      </p>
      <p>
        Assets with at least one assessed check:{" "}
        <span data-testid="assets">
          {report.assessed_assets} of {report.in_scope_assets} in scope ({completion(report.asset_completion)})
        </span>
        .
      </p>
      <p className="hint">
        Only pass and fail count as assessed. Not assessed, partial, inconclusive and blocked checks stay in the denominator. A
        not-applicable check leaves it only after a reviewer approves; until then it counts as pending.
      </p>

      <h2>Matrix</h2>
      <div className="table-scroll">
        <table data-testid="matrix">
          <thead>
            <tr>
              <th scope="col">Category</th>
              {COLUMNS.map(([key, label]) => (
                <th scope="col" key={key}>
                  {label}
                </th>
              ))}
              <th scope="col">Applicable</th>
              <th scope="col">Completion</th>
            </tr>
          </thead>
          <tbody>
            {Object.entries(report.by_category).map(([name, block]) => (
              <Row key={name} name={name.replaceAll("_", " ")} block={block} />
            ))}
          </tbody>
          <tfoot>
            <Row name="All checks" block={checks} total />
          </tfoot>
        </table>
      </div>
      {report.na_awaiting_approval > 0 && (
        <p data-testid="na-awaiting">
          Pending includes {report.na_awaiting_approval} not-applicable check
          {report.na_awaiting_approval === 1 ? "" : "s"} awaiting reviewer approval.
        </p>
      )}

      <h2>Limits</h2>
      <ul data-testid="exclusions">
        <li>
          {report.excluded.out_of_scope_assets} check{report.excluded.out_of_scope_assets === 1 ? "" : "s"} on assets
          no longer in scope {report.excluded.out_of_scope_assets === 1 ? "is" : "are"} not counted.
        </li>
        <li>
          {report.excluded.other_catalog_versions} check{report.excluded.other_catalog_versions === 1 ? "" : "s"} from
          other catalog versions {report.excluded.other_catalog_versions === 1 ? "is" : "are"} not counted.
        </li>
      </ul>
      {report.limits.length === 0 ? (
        <p>No blocked, partial, inconclusive or unapproved not-applicable checks.</p>
      ) : (
        <ul className="approvals" data-testid="limits">
          {report.limits.map((limit) => (
            <li key={limit.id} className="approval" data-limit={limit.id} data-status={limit.status}>
              <h3>
                {limit.title} <code>{limit.check_id}</code>
              </h3>
              <p>
                <strong>{LIMIT_STATUS[limit.status]}</strong> · {limit.category.replaceAll("_", " ")}
                {limit.asset_id ? (
                  <>
                    {" "}
                    · asset <code>{limit.asset_id}</code>
                  </>
                ) : (
                  " · engagement-wide"
                )}
              </p>
              <p>
                <strong>Reason:</strong> {limit.rationale ?? "none recorded"}
              </p>
              <p className="hint">Catalog limitation: {limit.limitation}</p>
            </li>
          ))}
        </ul>
      )}
      {report.limits_truncated && (
        <p data-testid="limits-truncated">
          Only the first {report.limits.length} open items are listed; the counts above include all of them.
        </p>
      )}
    </div>
  );
}
