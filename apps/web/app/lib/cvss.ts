/**
 * CVSS 3.1 base metrics in words. Only for reading and choosing values: the server
 * computes every score from the vector, so no arithmetic happens here.
 */
export const METRICS = [
  { key: "AV", name: "Attack vector", values: { N: "Network", A: "Adjacent network", L: "Local", P: "Physical" } },
  { key: "AC", name: "Attack complexity", values: { L: "Low", H: "High" } },
  { key: "PR", name: "Privileges required", values: { N: "None", L: "Low", H: "High" } },
  { key: "UI", name: "User interaction", values: { N: "None", R: "Required" } },
  { key: "S", name: "Scope", values: { U: "Unchanged", C: "Changed" } },
  { key: "C", name: "Confidentiality impact", values: { H: "High", L: "Low", N: "None" } },
  { key: "I", name: "Integrity impact", values: { H: "High", L: "Low", N: "None" } },
  { key: "A", name: "Availability impact", values: { H: "High", L: "Low", N: "None" } },
] as const;

export type MetricValues = Record<string, string>;

const PREFIX = "CVSS:3.1/";

/** The metric values in a vector, or null if it is not a complete 3.1 base vector. */
export function parseVector(vector: string | null): MetricValues | null {
  if (!vector?.startsWith(PREFIX)) return null;
  const values: MetricValues = {};
  for (const part of vector.slice(PREFIX.length).split("/")) {
    const [key, value] = part.split(":");
    values[key] = value;
  }
  const complete = METRICS.every(
    (metric) => values[metric.key] !== undefined && values[metric.key] in metric.values,
  );
  return complete ? values : null;
}

/** A vector in canonical order, or null until every metric has a value. */
export function buildVector(values: MetricValues): string | null {
  if (!METRICS.every((metric) => values[metric.key])) return null;
  return PREFIX + METRICS.map((metric) => `${metric.key}:${values[metric.key]}`).join("/");
}

export function describe(key: string, value: string): string {
  const metric = METRICS.find((m) => m.key === key);
  return (metric?.values as Record<string, string> | undefined)?.[value] ?? value;
}
