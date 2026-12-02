"use client";

/**
 * Who is signed in and which organizations they may use, loaded once per page load.
 *
 * Permissions here only decide what the interface offers. The API authorizes every
 * request itself, so a hidden link is a convenience, never the protection.
 */

import { useSearchParams } from "next/navigation";
import { createContext, useContext, useEffect, useState, type ReactNode } from "react";

import { ApiError, SIGNED_OUT_EVENT, UUID } from "./api";

export type Organization = {
  id: string;
  name: string;
  role: string;
  permissions: string[];
};

export type Session =
  | { state: "loading" }
  | { state: "signed_out" }
  | { state: "error"; message: string }
  | {
      state: "ready";
      user: { id: string; display_name: string };
      organizations: Organization[];
      /** The organization named by ?org=, if the user is a member of it. */
      current: Organization | null;
      /** ?org= was given but is not one of the user's organizations. */
      unknownOrg: boolean;
    };

const SessionContext = createContext<Session>({ state: "loading" });

async function load<T>(path: string): Promise<T> {
  const response = await fetch(path, {
    headers: { Accept: "application/json" },
    credentials: "same-origin",
    cache: "no-store",
  });
  if (!response.ok) throw new ApiError(response.status, undefined, `request failed (${response.status})`);
  return (await response.json()) as T;
}

export function SessionProvider({ children }: { children: ReactNode }) {
  const requested = useSearchParams().get("org");
  const [loaded, setLoaded] = useState<
    | { state: "loading" }
    | { state: "signed_out" }
    | { state: "error"; message: string }
    | { state: "ready"; user: { id: string; display_name: string }; organizations: Organization[] }
  >({ state: "loading" });

  useEffect(() => {
    let active = true;
    Promise.all([
      load<{ id: string; display_name: string }>("/v1/me"),
      load<Organization[]>("/v1/organizations"),
    ])
      .then(([user, organizations]) => {
        if (active) setLoaded({ state: "ready", user, organizations });
      })
      .catch((failure: unknown) => {
        if (!active) return;
        if (failure instanceof ApiError && failure.status === 401) setLoaded({ state: "signed_out" });
        else setLoaded({ state: "error", message: "Could not load your organizations." });
      });
    const signedOut = () => setLoaded({ state: "signed_out" });
    window.addEventListener(SIGNED_OUT_EVENT, signedOut);
    return () => {
      active = false;
      window.removeEventListener(SIGNED_OUT_EVENT, signedOut);
    };
  }, []);

  let session: Session;
  if (loaded.state === "ready") {
    const valid = requested !== null && UUID.test(requested);
    const current = valid ? loaded.organizations.find((org) => org.id === requested) ?? null : null;
    session = { ...loaded, current, unknownOrg: requested !== null && current === null };
  } else {
    session = loaded;
  }
  return <SessionContext.Provider value={session}>{children}</SessionContext.Provider>;
}

export function useSession(): Session {
  return useContext(SessionContext);
}

export function can(org: Organization | null, permission: string): boolean {
  return org !== null && org.permissions.includes(permission);
}
