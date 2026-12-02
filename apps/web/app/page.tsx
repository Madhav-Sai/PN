"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect } from "react";

import { Dashboard } from "./dashboard";
import { useSession } from "./lib/session";
import { withOrg } from "./lib/ui";

export default function Home() {
  const session = useSession();
  const router = useRouter();
  const ready = session.state === "ready" ? session : null;
  const only = ready && !ready.current && !ready.unknownOrg && ready.organizations.length === 1;

  useEffect(() => {
    // One organization: nothing to choose.
    if (only && ready) router.replace(withOrg("/", ready.organizations[0].id));
  }, [only, ready, router]);

  if (!ready) return null; // The shell shows loading, sign-in and error states.
  if (ready.current) {
    return (
      <div className="page">
        <h1>{ready.current.name}</h1>
        <p>
          You are signed in as {ready.user.display_name} with the <strong>{ready.current.role}</strong> role.
        </p>
        <Dashboard org={ready.current} />
      </div>
    );
  }
  if (ready.organizations.length === 0) {
    return (
      <div className="page">
        <h1>No organization yet</h1>
        <p>Your account is not a member of any active organization. Ask an organization owner to add you.</p>
      </div>
    );
  }
  return (
    <div className="page">
      <h1>Choose an organization</h1>
      <ul className="org-list">
        {ready.organizations.map((org) => (
          <li key={org.id}>
            <Link href={withOrg("/", org.id)}>{org.name}</Link> — {org.role}
          </li>
        ))}
      </ul>
    </div>
  );
}
