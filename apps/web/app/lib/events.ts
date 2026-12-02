"use client";

/**
 * Run events from `GET /v1/runs/{id}/events`. The endpoint speaks Server-Sent Events
 * but needs the X-Organization-ID header, which EventSource cannot send, so the page
 * polls with fetch and resumes from the last event id it saw (`Last-Event-ID`):
 * no duplicates and no gaps across reconnects.
 */

import { ApiError, reportStatus } from "./api";
import type { RunEvent } from "./types";

export type EventPage = { events: RunEvent[]; retryMs: number };

export function parseEvents(body: string): EventPage {
  const events: RunEvent[] = [];
  let retryMs = 2000;
  for (const block of body.split("\n\n")) {
    const fields: Record<string, string> = {};
    for (const line of block.split("\n")) {
      const colon = line.indexOf(": ");
      if (colon > 0) fields[line.slice(0, colon)] = line.slice(colon + 2);
    }
    if (fields.retry && /^\d{1,6}$/.test(fields.retry)) retryMs = Number(fields.retry);
    if (fields.id && fields.data) {
      try {
        const data = JSON.parse(fields.data) as Omit<RunEvent, "id">;
        events.push({ ...data, id: fields.id });
      } catch {
        // A malformed block is skipped; the cursor stays at the last good event.
      }
    }
  }
  return { events, retryMs };
}

export async function fetchEvents(runId: string, org: string, after: string | null): Promise<EventPage> {
  const headers: Record<string, string> = { "X-Organization-ID": org, Accept: "text/event-stream" };
  if (after) headers["Last-Event-ID"] = after;
  const response = await fetch(`/v1/runs/${runId}/events`, {
    headers,
    credentials: "same-origin",
    cache: "no-store",
  });
  reportStatus(response.status);
  if (!response.ok) throw new ApiError(response.status, undefined, `request failed (${response.status})`);
  return parseEvents(await response.text());
}
