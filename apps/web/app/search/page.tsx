"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";

import { ApiError, api } from "../lib/api";
import { useSession } from "../lib/session";
import { Notice, withOrg } from "../lib/ui";

type Hit = { kind: "engagement" | "finding" | "asset"; id: string; title: string; detail: string; engagement_id: string };

const HREF: Record<Hit["kind"], (hit: Hit) => string> = {
  engagement: (hit) => `/engagements/${hit.id}`,
  finding: (hit) => `/findings/${hit.id}`,
  asset: (hit) => `/assets/${hit.id}`,
};

function Results() {
  const params = useSearchParams();
  const query = (params.get("q") ?? "").trim();
  const session = useSession();
  const org = session.state === "ready" ? session.current : null;
  const [hits, setHits] = useState<Hit[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!org || query.length < 2) return;
    setHits(null);
    api<Hit[]>(`/v1/search?q=${encodeURIComponent(query)}`, org.id)
      .then(setHits)
      .catch((failure) => setError(failure instanceof ApiError ? failure.message : "Search failed"));
  }, [org, query]);

  if (!org) return null;
  return (
    <div className="page">
      <h1>Search</h1>
      <form role="search" action="/search">
        <input type="hidden" name="org" value={org.id} />
        <label htmlFor="search-query">Search engagements, findings and assets</label>
        <input id="search-query" name="q" type="search" minLength={2} maxLength={100} defaultValue={query} />
        <button type="submit">Search</button>
      </form>
      {query.length < 2 ? (
        <p className="hint">Type at least two characters.</p>
      ) : error ? (
        <Notice kind="error">{error}</Notice>
      ) : !hits ? (
        <p>Searching…</p>
      ) : hits.length === 0 ? (
        <p>Nothing found for “{query}”.</p>
      ) : (
        <ul className="plain" data-testid="search-results">
          {hits.map((hit) => (
            <li key={`${hit.kind}:${hit.id}`} data-kind={hit.kind}>
              <Link href={withOrg(HREF[hit.kind](hit), org.id)}>{hit.title}</Link>{" "}
              <span className="hint">{hit.detail}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export default function SearchPage() {
  return (
    <Suspense fallback={<p>Loading…</p>}>
      <Results />
    </Suspense>
  );
}
