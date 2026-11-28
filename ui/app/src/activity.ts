import { useEffect, useState } from "react";
import { ACTIVITY_CHANGED, fetchUnreadNotifications, type AgentToolCall } from "./api";

/**
 * How many of the person's notifications they have not seen (apps/cloud/notifications.py), for
 * the rail's Activity badge: read when shown and when the window comes back, then kept current
 * by the change feed (`event: activity`, cloud/events.ts) and by Activity reading them — both
 * as `ACTIVITY_CHANGED` with `{unread}`. No polling.
 */
export function useUnread(): number {
  const [unread, setUnread] = useState(0);
  useEffect(() => {
    let alive = true;
    const load = () => {
      fetchUnreadNotifications().then(
        (r) => alive && setUnread(r.unread),
        // Offline or signed out: the badge stays as it was.
        () => {},
      );
    };
    const changed = (e: Event) => setUnread((e as CustomEvent<{ unread: number }>).detail.unread);
    load();
    window.addEventListener(ACTIVITY_CHANGED, changed);
    window.addEventListener("focus", load);
    return () => {
      alive = false;
      window.removeEventListener(ACTIVITY_CHANGED, changed);
      window.removeEventListener("focus", load);
    };
  }, []);
  return unread;
}

/** Anything the Activity page lists, by the agent it is under (the menu counts them). */
export interface ActivityEntry {
  id: string;
  agent: string | null;
}

/** How far apart one agent's calls may be and still be one run. */
export const RUN_GAP_MS = 10 * 60 * 1000;

/** One agent's tool calls made close together: shown as one entry, newest call first. */
export interface ToolRun {
  /** Its newest call's. */
  id: string;
  agent: string;
  calls: AgentToolCall[];
}

/**
 * The calls (newest first) as runs, newest first: each agent's calls each at most
 * `gap` after the one before, so an AI app's many calls read as one entry. Two agents used
 * at once each get their own run.
 */
export function toRuns(calls: AgentToolCall[], gap = RUN_GAP_MS): ToolRun[] {
  const runs: ToolRun[] = [];
  const open = new Map<string, ToolRun>();
  for (const call of calls) {
    const run = open.get(call.agent);
    const oldest = run?.calls[run.calls.length - 1];
    if (run && oldest && Date.parse(oldest.created_at) - Date.parse(call.created_at) <= gap) {
      run.calls.push(call);
    } else {
      const fresh = { id: call.id, agent: call.agent, calls: [call] };
      open.set(call.agent, fresh);
      runs.push(fresh);
    }
  }
  return runs;
}
