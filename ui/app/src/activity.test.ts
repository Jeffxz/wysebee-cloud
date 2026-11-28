import { act, renderHook, waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { mockFetch, reply } from "../../test/fetch";
import { useFetchTransport } from "../../test/transport";
import { ACTIVITY_CHANGED } from "./api";
import { toRuns, useUnread } from "./activity";
import type { AgentToolCall } from "./api";

useFetchTransport();

describe("useUnread", () => {
  it("reads the count, follows the change feed, and reads again when the window comes back", async () => {
    const f = mockFetch({ "GET /api/v1/notifications/unread": { unread: 2 } });
    const { result, unmount } = renderHook(() => useUnread());
    await waitFor(() => expect(result.current).toBe(2));
    act(() => {
      window.dispatchEvent(new CustomEvent(ACTIVITY_CHANGED, { detail: { unread: 5 } }));
    });
    expect(result.current).toBe(5);
    f.set("GET /api/v1/notifications/unread", { unread: 1 });
    act(() => {
      window.dispatchEvent(new Event("focus"));
    });
    await waitFor(() => expect(result.current).toBe(1));
    // A failed read leaves it as it was.
    f.set("GET /api/v1/notifications/unread", reply(503, { detail: "down" }));
    act(() => {
      window.dispatchEvent(new Event("focus"));
    });
    await waitFor(() => expect(f.to("GET /api/v1/notifications/unread")).toHaveLength(3));
    expect(result.current).toBe(1);
    // An answer that comes after it is gone is dropped.
    f.set("GET /api/v1/notifications/unread", { unread: 9 });
    act(() => {
      window.dispatchEvent(new Event("focus"));
    });
    unmount();
    await waitFor(() => expect(f.to("GET /api/v1/notifications/unread")).toHaveLength(4));
  });
});

const call = (id: string, agent: string, at: string): AgentToolCall => ({
  id, agent, tool: "t", arguments: {}, outcome: "ok", detail: null, source: "ai_app", created_at: `2026-11-28T${at}:00Z`,
});

describe("toRuns", () => {
  it("makes each agent's calls close together one run, newest first, two agents used at once their own", () => {
    // Newest first, as the cloud lists them.
    const calls = [
      call("c6", "scout", "12:30"),
      call("c5", "desk", "12:09"),
      call("c4", "scout", "12:08"),
      call("c3", "scout", "12:00"),
      call("c2", "desk", "11:59"),
      call("c1", "scout", "11:45"),
    ];
    const runs = toRuns(calls);
    expect(runs.map((r) => [r.id, r.agent, r.calls.map((c) => c.id)])).toEqual([
      ["c6", "scout", ["c6"]],
      ["c5", "desk", ["c5", "c2"]],
      ["c4", "scout", ["c4", "c3"]],
      ["c1", "scout", ["c1"]],
    ]);
    // A wider gap joins them.
    expect(toRuns(calls, 60 * 60 * 1000).map((r) => r.calls.length)).toEqual([4, 2]);
    expect(toRuns([])).toEqual([]);
  });
});
