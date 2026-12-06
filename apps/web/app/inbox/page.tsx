"use client";

import Link from "next/link";
import { Suspense, useEffect, useState } from "react";

import { ApiError, api } from "../lib/api";
import { useSession } from "../lib/session";
import { Notice, withOrg } from "../lib/ui";

type Item = {
  kind: string;
  count: number;
  engagement_id: string | null;
  engagement_name: string | null;
};
type Inbox = { total: number; items: Item[] };

const KINDS: Record<
  string,
  { label: string; href: (e: string | null) => string }
> = {
  approval: {
    label: "Action approvals waiting for a decision",
    href: () => "/approvals",
  },
  scope_draft: {
    label: "Scope drafts waiting for approval",
    href: (e) => `/engagements/${e}`,
  },
  finding_review: {
    label: "Candidate findings waiting for review",
    href: (e) => `/engagements/${e}/findings`,
  },
  not_applicable: {
    label: "Not-applicable checks waiting for approval",
    href: (e) => `/engagements/${e}/checks`,
  },
  scope_review: {
    label: "Out-of-scope assets waiting for review",
    href: (e) => `/engagements/${e}/assets`,
  },
  deletion: {
    label: "Deletion requests waiting for a decision",
    href: () => "/settings/organization",
  },
};

function InboxList() {
  const session = useSession();
  const org = session.state === "ready" ? session.current : null;
  const [inbox, setInbox] = useState<Inbox | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    if (!org) return;
    let active = true;
    api<Inbox>("/v1/inbox", org.id)
      .then((body) => active && setInbox(body))
      .catch(
        (failure) =>
          active &&
          setError(
            failure instanceof ApiError
              ? failure.message
              : "Could not load the inbox",
          ),
      );
    return () => {
      active = false;
    };
  }, [org]);
  if (!org) return null;
  return (
    <section aria-labelledby="inbox-heading">
      <h1 id="inbox-heading">Inbox</h1>
      <p>
        Work waiting on a decision your role ({org.role}) can make. It updates
        each time you open it.
      </p>
      {error && <Notice kind="error">{error}</Notice>}
      {!inbox && !error && <p>Loading…</p>}
      {inbox && inbox.items.length === 0 && (
        <p data-testid="inbox-empty">Nothing is waiting for you.</p>
      )}
      {inbox && inbox.items.length > 0 && (
        <ul className="inbox" data-testid="inbox-items">
          {inbox.items.map((item) => {
            const kind = KINDS[item.kind] ?? {
              label: item.kind,
              href: () => "/",
            };
            const where = item.engagement_id
              ? ` in ${item.engagement_name ?? "an engagement"}`
              : "";
            return (
              <li
                key={`${item.kind}-${item.engagement_id ?? "org"}`}
                data-kind={item.kind}
              >
                <Link href={withOrg(kind.href(item.engagement_id), org.id)}>
                  <strong>{item.count}</strong> {kind.label.toLowerCase()}
                  {where}
                </Link>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}

export default function InboxPage() {
  return (
    <Suspense fallback={<p>Loading…</p>}>
      <InboxList />
    </Suspense>
  );
}
