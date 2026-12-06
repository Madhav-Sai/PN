"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { api } from "./lib/api";
import type { Organization } from "./lib/session";
import { withOrg } from "./lib/ui";

type Progress = {
  engagement_id: string;
  name: string;
  status: string;
  applicable_checks: number | null;
  assessed_checks: number | null;
  open_findings: number | null;
  confirmed_findings: number | null;
};
type Overview = {
  findings_by_status: Record<string, number> | null;
  confirmed_by_severity: Record<string, number> | null;
  engagements: Progress[];
};

const SEVERITY_ORDER = [
  "critical",
  "high",
  "medium",
  "low",
  "none",
  "unscored",
];
const STATUS_ORDER = [
  "candidate",
  "needs_evidence",
  "confirmed",
  "rejected",
  "duplicate",
];

function ordered(
  values: Record<string, number>,
  order: string[],
): [string, number][] {
  const known = order
    .filter((key) => key in values)
    .map((key) => [key, values[key]] as [string, number]);
  const rest = Object.entries(values).filter(([key]) => !order.includes(key));
  return [...known, ...rest];
}

/** A bar chart that is also a plain table: screen readers read the numbers, the bars are decoration. */
function Bars({
  title,
  rows,
  testId,
}: {
  title: string;
  rows: [string, number][];
  testId: string;
}) {
  const max = Math.max(1, ...rows.map(([, value]) => value));
  return (
    <figure className="chart" data-testid={testId}>
      <figcaption>{title}</figcaption>
      {rows.length === 0 ? (
        <p>None yet.</p>
      ) : (
        <table>
          <tbody>
            {rows.map(([label, value]) => (
              <tr key={label}>
                <th scope="row">{label.replace(/_/g, " ")}</th>
                <td className="chart-value">{value}</td>
                <td className="chart-bar" aria-hidden="true">
                  <span
                    className={`bar bar-${label}`}
                    style={{ width: `${(value / max) * 100}%` }}
                  />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </figure>
  );
}

export function Charts({ org }: { org: Organization }) {
  const [data, setData] = useState<Overview | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let active = true;
    api<Overview>("/v1/dashboard", org.id)
      .then((overview) => active && setData(overview))
      .catch(() => active && setFailed(true));
    return () => {
      active = false;
    };
  }, [org.id]);
  if (failed) return null; // The engagement list below still works.
  if (!data) return <p>Loading overview…</p>;
  const withChecks = data.engagements.filter(
    (e) => e.applicable_checks !== null && e.applicable_checks > 0,
  );
  return (
    <section aria-labelledby="overview-heading" className="charts">
      <h2 id="overview-heading">Overview</h2>
      <div className="chart-grid">
        {data.findings_by_status && (
          <Bars
            title="Findings by status"
            rows={ordered(data.findings_by_status, STATUS_ORDER)}
            testId="chart-status"
          />
        )}
        {data.confirmed_by_severity && (
          <Bars
            title="Confirmed findings by severity"
            rows={ordered(data.confirmed_by_severity, SEVERITY_ORDER)}
            testId="chart-severity"
          />
        )}
      </div>
      {withChecks.length > 0 && (
        <figure className="chart" data-testid="chart-coverage">
          <figcaption>
            Check coverage of open engagements (decided of applicable)
          </figcaption>
          <table>
            <tbody>
              {withChecks.map((e) => {
                const share = Math.round(
                  ((e.assessed_checks ?? 0) / (e.applicable_checks ?? 1)) * 100,
                );
                return (
                  <tr key={e.engagement_id}>
                    <th scope="row">
                      <Link
                        href={withOrg(
                          `/engagements/${e.engagement_id}/checks`,
                          org.id,
                        )}
                      >
                        {e.name}
                      </Link>
                    </th>
                    <td className="chart-value">
                      {e.assessed_checks}/{e.applicable_checks} ({share}%)
                    </td>
                    <td className="chart-bar" aria-hidden="true">
                      <span
                        className="bar bar-coverage"
                        style={{ width: `${share}%` }}
                      />
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </figure>
      )}
    </section>
  );
}
