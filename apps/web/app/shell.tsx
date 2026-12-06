"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useId, useState, type ReactNode } from "react";

import { api } from "./lib/api";
import { can, useSession, type Organization } from "./lib/session";
import { Notice, withOrg } from "./lib/ui";

type NavItem = { label: string; href: string; permission: string | null };

/** Which permission each screen needs, so a deep link explains itself before any call. */
const ROUTES: { pattern: RegExp; permission: string }[] = [
  { pattern: /^\/engagements\/new$/, permission: "create_engagement_draft" },
  {
    pattern: /^\/engagements\/[^/]+\/findings\/new$/,
    permission: "draft_finding",
  },
  { pattern: /^\/engagements\/[^/]+\/assets$/, permission: "read_inventory" },
  { pattern: /^\/engagements\/[^/]+\/checks$/, permission: "read_checks" },
  { pattern: /^\/assets\/[^/]+$/, permission: "read_inventory" },
  { pattern: /^\/settings\/organization$/, permission: "read_organization" },
  { pattern: /^\/search$/, permission: "read_organization" },
  { pattern: /^\/inbox$/, permission: "read_organization" },
  { pattern: /^\/engagements\/[^/]+\/findings$/, permission: "read_findings" },
  { pattern: /^\/engagements\/[^/]+\/coverage$/, permission: "read_checks" },
  { pattern: /^\/engagements\/[^/]+\/runs$/, permission: "read_runs" },
  { pattern: /^\/engagements\/[^/]+\/evidence$/, permission: "read_artifact" },
  { pattern: /^\/engagements\/[^/]+\/reports$/, permission: "read_reports" },
  { pattern: /^\/runs\/[^/]+$/, permission: "read_runs" },
  { pattern: /^\/approvals$/, permission: "decide_approval" },
  { pattern: /^\/settings\/models$/, permission: "read_ai_status" },
  { pattern: /^\/findings\/[^/]+$/, permission: "read_findings" },
  { pattern: /^\/artifacts\/[^/]+$/, permission: "read_artifact" },
  { pattern: /^\/engagements\/[^/]+$/, permission: "read_engagement_draft" },
];

export function requiredPermission(pathname: string): string | null {
  return (
    ROUTES.find((route) => route.pattern.test(pathname))?.permission ?? null
  );
}

function navigation(pathname: string, org: Organization): NavItem[] {
  const items: NavItem[] = [
    { label: "Overview", href: "/", permission: null },
    { label: "Approvals", href: "/approvals", permission: "decide_approval" },
    {
      label: "Models and budget",
      href: "/settings/models",
      permission: "read_ai_status",
    },
    {
      label: "Organization",
      href: "/settings/organization",
      permission: "read_organization",
    },
  ];
  const engagement = pathname.match(/^\/engagements\/([^/]+)/)?.[1];
  if (engagement && engagement !== "new") {
    items.push(
      {
        label: "Engagement",
        href: `/engagements/${engagement}`,
        permission: "read_engagement_draft",
      },
      {
        label: "Findings",
        href: `/engagements/${engagement}/findings`,
        permission: "read_findings",
      },
      {
        label: "Assets",
        href: `/engagements/${engagement}/assets`,
        permission: "read_inventory",
      },
      {
        label: "Checks",
        href: `/engagements/${engagement}/checks`,
        permission: "read_checks",
      },
      {
        label: "Coverage",
        href: `/engagements/${engagement}/coverage`,
        permission: "read_checks",
      },
      {
        label: "Evidence",
        href: `/engagements/${engagement}/evidence`,
        permission: "read_artifact",
      },
      {
        label: "Runs",
        href: `/engagements/${engagement}/runs`,
        permission: "read_runs",
      },
      {
        label: "Reports",
        href: `/engagements/${engagement}/reports`,
        permission: "read_reports",
      },
    );
  }
  return items.filter(
    (item) => item.permission === null || can(org, item.permission),
  );
}

function OrganizationSelector({
  organizations,
  current,
}: {
  organizations: Organization[];
  current: Organization | null;
}) {
  const router = useRouter();
  const id = useId();
  return (
    <div className="org-selector">
      <label htmlFor={id}>Organization</label>
      <select
        id={id}
        value={current?.id ?? ""}
        onChange={(event) => {
          // Resources belong to one organization, so switching starts from the overview.
          if (event.target.value) router.push(withOrg("/", event.target.value));
        }}
      >
        {current === null && <option value="">Choose…</option>}
        {organizations.map((org) => (
          <option key={org.id} value={org.id}>
            {org.name} ({org.role})
          </option>
        ))}
      </select>
    </div>
  );
}

function Content({
  pathname,
  children,
}: {
  pathname: string;
  children: ReactNode;
}) {
  const session = useSession();
  if (session.state === "loading") return <p>Loading…</p>;
  if (session.state === "signed_out") {
    return (
      <Notice kind="error">
        Your session has ended. <a href="/v1/auth/login">Sign in again</a>.
      </Notice>
    );
  }
  if (session.state === "error")
    return <Notice kind="error">{session.message}</Notice>;
  if (session.unknownOrg) {
    return (
      <Notice kind="error">
        This organization is not available to you. Choose another one above.
      </Notice>
    );
  }
  const needed = requiredPermission(pathname);
  if (needed !== null && session.current === null) {
    return (
      <Notice kind="info">
        Choose an organization above to open this page.
      </Notice>
    );
  }
  if (
    needed !== null &&
    session.current !== null &&
    !can(session.current, needed)
  ) {
    return (
      <Notice kind="error">
        Your role ({session.current.role}) cannot open this page.{" "}
        <Link href={withOrg("/", session.current.id)}>
          Back to the overview
        </Link>
        .
      </Notice>
    );
  }
  return <>{children}</>;
}

/** How many decisions wait on this member; refreshed on each page change. */
function useWaiting(org: Organization | null, pathname: string): number {
  const [total, setTotal] = useState(0);
  useEffect(() => {
    // A page the role cannot open makes no calls at all, the badge's included.
    const needed = requiredPermission(pathname);
    if (
      !org ||
      !can(org, "read_organization") ||
      (needed !== null && !can(org, needed))
    )
      return;
    let active = true;
    api<{ total: number }>("/v1/inbox", org.id)
      .then((body) => active && setTotal(body.total))
      .catch(() => active && setTotal(0));
    return () => {
      active = false;
    };
  }, [org, pathname]);
  return org ? total : 0;
}

export function Shell({ children }: { children: ReactNode }) {
  const session = useSession();
  const pathname = usePathname();
  const [menuOpen, setMenuOpen] = useState(false);
  const menuId = useId();
  // A new page closes the menu on small screens.
  useEffect(() => setMenuOpen(false), [pathname]);

  const ready = session.state === "ready" ? session : null;
  const current = ready?.current ?? null;
  const items = current ? navigation(pathname, current) : [];
  const waiting = useWaiting(current, pathname);

  return (
    <>
      <a className="skip-link" href="#content">
        Skip to content
      </a>
      <header className="shell-header">
        <Link className="brand" href={current ? withOrg("/", current.id) : "/"}>
          PN Sentinel
        </Link>
        {ready && ready.organizations.length > 0 && (
          <OrganizationSelector
            organizations={ready.organizations}
            current={current}
          />
        )}
        {current && (
          <form role="search" className="shell-search" action="/search">
            <input type="hidden" name="org" value={current.id} />
            <label htmlFor="shell-search" className="visually-hidden">
              Search
            </label>
            <input
              id="shell-search"
              name="q"
              type="search"
              minLength={2}
              maxLength={100}
              placeholder="Search"
            />
          </form>
        )}
        {current && (
          <Link
            className="inbox-link"
            href={withOrg("/inbox", current.id)}
            data-testid="inbox-link"
          >
            Inbox
            {waiting > 0 && (
              <span className="badge" aria-label={`${waiting} waiting`}>
                {waiting}
              </span>
            )}
          </Link>
        )}
        {ready && <span className="user">{ready.user.display_name}</span>}
        {items.length > 0 && (
          <button
            type="button"
            className="menu-toggle"
            aria-expanded={menuOpen}
            aria-controls={menuId}
            onClick={() => setMenuOpen((open) => !open)}
          >
            Menu
          </button>
        )}
      </header>
      {items.length > 0 && current && (
        <nav
          aria-label="Main"
          id={menuId}
          className={menuOpen ? "shell-nav open" : "shell-nav"}
        >
          <ul>
            {items.map((item) => (
              <li key={item.href}>
                <Link
                  href={withOrg(item.href, current.id)}
                  aria-current={pathname === item.href ? "page" : undefined}
                >
                  {item.label}
                </Link>
              </li>
            ))}
          </ul>
        </nav>
      )}
      <main id="content" tabIndex={-1}>
        <Content pathname={pathname}>{children}</Content>
      </main>
    </>
  );
}
