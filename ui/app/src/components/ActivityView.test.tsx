import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import "../i18n";
import { mockFetch, reply } from "../../../test/fetch";
import { useFetchTransport } from "../../../test/transport";
import { ACTIVITY_CHANGED } from "../api";
import { resetAgents } from "../agents";

vi.mock("./BrowserNotifySwitch", () => ({ BrowserNotifySwitch: () => <div data-testid="browser-switch" /> }));
import { ActivityView } from "./ActivityView";

useFetchTransport();

const LIST = "GET /api/v1/notifications?limit=100";
const READ = "POST /api/v1/notifications/read";
const note = (id: string, title: string, read: boolean, body = "", agent: string | null = null) => ({ id, title, body, agent, created_at: "2026-11-14T10:00:00Z", read });
const CALLS = "GET /api/v1/agent-tool-calls?limit=300";
const AGENTS = { [CALLS]: { calls: [] }, "GET /agent/agents": { rows: [{ agent_name: "wysebee", label: "Wysebee", updated_at: null }, { agent_name: "scout", label: "Scout", avatar: "🧭", updated_at: null }] } };

function listen() {
  const seen: number[] = [];
  const on = (e: Event) => seen.push((e as CustomEvent<{ unread: number }>).detail.unread);
  window.addEventListener(ACTIVITY_CHANGED, on);
  return { seen, stop: () => window.removeEventListener(ACTIVITY_CHANGED, on) };
}

beforeEach(() => resetAgents());

describe("ActivityView", () => {
  it("shows the agent each one is from, by its picture and name, else its handle", async () => {
    mockFetch({
      ...AGENTS,
      [LIST]: { notifications: [note("n3", "From scout", true, "", "scout"), note("n2", "From a gone agent", true, "", "gone"), note("n1", "From nobody", true)], unread: 0 },
    });
    render(<ActivityView />);
    const list = await screen.findByRole("list", { name: "Activity" });
    const rows = within(list).getAllByRole("listitem");
    await waitFor(() => expect(within(rows[0]).getByText("Scout")).toBeTruthy());
    expect(within(rows[1]).getByText("@gone")).toBeTruthy();
    expect(within(rows[2]).queryByText(/^@|Scout/)).toBeNull();
    expect(screen.getByTestId("browser-switch")).toBeTruthy();
  });

  it("shows only one agent's when asked, and tells the menu what it read", async () => {
    mockFetch({
      ...AGENTS,
      [LIST]: { notifications: [note("n3", "From scout", true, "", "scout"), note("n1", "From nobody", true)], unread: 0 },
    });
    const onItems = vi.fn();
    const { rerender } = render(<ActivityView agent="scout" onItems={onItems} />);
    const list = await screen.findByRole("list", { name: "Activity" });
    expect(within(list).getAllByRole("listitem").map((li) => li.querySelector("h2")?.textContent)).toEqual(["From scout"]);
    // One agent's: no browser switch, which is for all of it.
    expect(screen.queryByTestId("browser-switch")).toBeNull();
    expect(onItems).toHaveBeenLastCalledWith([expect.objectContaining({ id: "n3" }), expect.objectContaining({ id: "n1" })]);
    // An agent with none: said, by its name, else its handle.
    rerender(<ActivityView agent="wysebee" onItems={onItems} />);
    expect(await screen.findByText("No activity from Wysebee.")).toBeTruthy();
    rerender(<ActivityView agent="gone" onItems={onItems} />);
    expect(screen.getByText("No activity from @gone.")).toBeTruthy();
    expect(screen.queryByText("No activity yet")).toBeNull();
  });

  it("lists the notifications newest first, marks the new ones, and reads them", async () => {
    const { seen, stop } = listen();
    const f = mockFetch({
      ...AGENTS,
      [LIST]: { notifications: [note("n2", "Report ready", false, "**Done.**"), note("n1", "Earlier", true)], unread: 1 },
      [READ]: { read: 1 },
    });
    render(<ActivityView />);
    expect(screen.getByText("Loading…")).toBeTruthy();
    const list = await screen.findByRole("list", { name: "Activity" });
    const rows = within(list).getAllByRole("listitem");
    expect(rows.map((r) => within(r).getByRole("heading").textContent)).toEqual(["Report ready", "Earlier"]);
    expect(within(rows[0]).getByText("New")).toBeTruthy();
    expect(within(rows[1]).queryByText("New")).toBeNull();
    expect(within(rows[0]).getByText("Done.").tagName).toBe("STRONG");
    expect(rows[0].querySelector("time")?.getAttribute("dateTime")).toBe("2026-11-14T10:00:00Z");
    await waitFor(() => expect(f.to(READ)).toHaveLength(1));
    await waitFor(() => expect(seen).toContain(0));
    // A new one while open: read and shown at once; the earlier new one stays marked.
    f.set(LIST, { notifications: [note("n3", "Another", false), note("n2", "Report ready", true), note("n1", "Earlier", true)], unread: 1 });
    act(() => {
      window.dispatchEvent(new CustomEvent(ACTIVITY_CHANGED, { detail: { unread: 1 } }));
    });
    expect(await screen.findByText("Another")).toBeTruthy();
    await waitFor(() => expect(f.to(READ)).toHaveLength(2));
    expect(screen.getAllByText("New")).toHaveLength(2);
    stop();
  });

  it("deletes one with its trash button, and says why when it cannot", async () => {
    let refuse = false;
    const f = mockFetch({
      ...AGENTS,
      [LIST]: { notifications: [note("n2", "Second", true), note("n1", "First", true)], unread: 0 },
      "DELETE /api/v1/notifications/n2": () => (refuse ? reply(503, { detail: "cloud down" }) : reply(204, null)),
      "DELETE /api/v1/notifications/n1": reply(204, null),
    });
    render(<ActivityView />);
    await screen.findByText("Second");
    refuse = true;
    await userEvent.click(screen.getByRole("button", { name: "Delete “Second”" }));
    expect(await screen.findByText(/cloud down/)).toBeTruthy();
    expect(screen.getByText("Second")).toBeTruthy();
    refuse = false;
    await userEvent.click(screen.getByRole("button", { name: "Delete “Second”" }));
    await waitFor(() => expect(screen.queryByText("Second")).toBeNull());
    expect(screen.queryByText(/cloud down/)).toBeNull();
    expect(f.to("DELETE /api/v1/notifications/n2")).toHaveLength(2);
    await userEvent.click(screen.getByRole("button", { name: "Delete “First”" }));
    expect(await screen.findByText("No activity yet")).toBeTruthy();
  });

  it("says when there is nothing yet, and nothing is read", async () => {
    const f = mockFetch({ ...AGENTS, [LIST]: { notifications: [], unread: 0 } });
    render(<ActivityView />);
    expect(await screen.findByText("No activity yet")).toBeTruthy();
    expect(f.to(READ)).toHaveLength(0);
  });

  it("says why they could not be read, before and after they were", async () => {
    const f = mockFetch({ ...AGENTS, [LIST]: reply(503, { detail: "cloud down" }) });
    const { unmount } = render(<ActivityView />);
    expect(await screen.findByText(/cloud down/)).toBeTruthy();
    unmount();
    f.set(LIST, { notifications: [note("n1", "Earlier", true)], unread: 0 });
    render(<ActivityView />);
    expect(await screen.findByText("Earlier")).toBeTruthy();
    f.set(LIST, reply(503, { detail: "down again" }));
    act(() => {
      window.dispatchEvent(new CustomEvent(ACTIVITY_CHANGED, { detail: { unread: 1 } }));
    });
    expect(await screen.findByText(/down again/)).toBeTruthy();
    expect(screen.getByText("Earlier")).toBeTruthy();
  });
});

const used = (id: string, agent: string, at: string, more: Record<string, unknown> = {}) => ({
  id, agent, tool: "browser_navigate", arguments: { url: "https://example.com" }, outcome: "ok", detail: null, source: "ai_app", created_at: at, ...more,
});

describe("ActivityView: what AI apps did with the agents", () => {
  it("shows each agent's tool calls as runs among the notifications, newest first, never New", async () => {
    const f = mockFetch({
      ...AGENTS,
      [LIST]: { notifications: [note("n2", "Done", false, "", "scout"), note("n1", "Old note", true, "", "wysebee")], unread: 1 },
      [READ]: { read: 1 },
      [CALLS]: {
        calls: [
          used("c5", "scout", "2026-11-14T10:05:00Z", { tool: "browser_type", arguments: { text: "hi", password: "[redacted]" }, outcome: "refused", detail: "Not allowed here." }),
          used("c4", "scout", "2026-11-14T10:04:00Z", { tool: "browser_click", arguments: "{\"big\": \"yyy… (+9 characters)", source: "page" }),
          used("c3", "scout", "2026-11-14T10:03:00Z", { tool: "browser_snapshot", arguments: {}, outcome: "timed_out" }),
          used("c2", "scout", "2026-11-14T10:02:00Z", { tool: "browser_screenshot", arguments: null, outcome: "failed", detail: "Tab closed." }),
          used("c1", "scout", "2026-11-14T09:58:00Z"),
          // Two in the same minute: one time, not a range of the same twice.
          used("c0b", "wysebee", "2026-11-14T08:00:30Z", { tool: "send_notification" }),
          used("c0", "wysebee", "2026-11-14T08:00:00Z", { tool: "send_notification" }),
        ],
      },
    });
    const onItems = vi.fn();
    render(<ActivityView onItems={onItems} />);
    const list = await screen.findByRole("list", { name: "Activity" });
    const rows = within(list).getAllByRole("listitem");
    // The run's newest call (10:05) is newer than the note (10:00); Wysebee's two calls oldest.
    expect(rows.map((r) => within(r).getByRole("heading").textContent)).toEqual(["Used 5 tools", "Done", "Old note", "Used 2 tools"]);
    const run = rows[0];
    await waitFor(() => expect(within(run).getByText("Scout")).toBeTruthy());
    expect(within(run).getByText("browser_type, browser_click, browser_snapshot +2 more")).toBeTruthy();
    expect(within(run).getByText("3 didn't run")).toBeTruthy();
    expect(within(run).queryByText("New")).toBeNull();
    expect(run.querySelector("time")?.getAttribute("dateTime")).toBe("2026-11-14T10:05:00Z");
    expect(run.querySelector("time")?.textContent).toContain("–");
    expect(within(rows[3]).queryByText(/didn't run/)).toBeNull();
    expect(rows[3].querySelector("time")?.textContent).not.toContain("–");
    // The menu counts runs as entries.
    await waitFor(() => expect(onItems).toHaveBeenLastCalledWith([expect.objectContaining({ id: "n2" }), expect.objectContaining({ id: "n1" }), expect.objectContaining({ id: "c5" }), expect.objectContaining({ id: "c0b" })]));
    // Opened: each call oldest first, with its outcome, arguments as sent and why it did not answer.
    const toggle = within(run).getByRole("button", { name: /^Used 5 tools/ });
    expect(toggle.getAttribute("aria-expanded")).toBe("false");
    await userEvent.click(toggle);
    expect(toggle.getAttribute("aria-expanded")).toBe("true");
    const steps = within(within(run).getByRole("list", { name: "Used 5 tools" })).getAllByRole("listitem");
    expect(steps.map((s) => s.querySelector(".font-mono")?.textContent)).toEqual(["browser_navigate", "browser_screenshot", "browser_snapshot", "browser_click", "browser_type"]);
    expect(steps.map((s) => within(s).getByText(/^(Done|Failed|Refused|Timed out)$/).textContent)).toEqual(["Done", "Failed", "Timed out", "Done", "Refused"]);
    expect(within(steps[0]).getByText(/"url": "https:\/\/example.com"/)).toBeTruthy();
    expect(within(steps[1]).getByText("No arguments")).toBeTruthy();
    expect(within(steps[1]).getByText("Tab closed.")).toBeTruthy();
    expect(within(steps[2]).getByText("No arguments")).toBeTruthy();
    expect(within(steps[3]).getByText("{\"big\": \"yyy… (+9 characters)")).toBeTruthy();
    expect(within(steps[3]).getByText("from a page")).toBeTruthy();
    expect(within(steps[4]).getByText(/"password": "\[redacted\]"/)).toBeTruthy();
    expect(within(steps[4]).queryByText("from a page")).toBeNull();
    await userEvent.click(toggle);
    expect(within(run).queryByRole("list")).toBeNull();
    // Their badge is the notifications' alone.
    await waitFor(() => expect(f.to(READ)).toHaveLength(1));
  });

  it("shows one agent's runs, deletes a whole run, says why when it cannot, and reads again on coming back", async () => {
    let refuse = true;
    const f = mockFetch({
      ...AGENTS,
      [LIST]: { notifications: [], unread: 0 },
      [CALLS]: { calls: [used("c2", "desk", "2026-11-14T10:01:00Z"), used("c1", "scout", "2026-11-14T10:00:00Z")] },
      "POST /api/v1/agent-tool-calls/delete": () => (refuse ? reply(503, { detail: "cloud down" }) : { deleted: 1 }),
    });
    render(<ActivityView agent="desk" />);
    const list = await screen.findByRole("list", { name: "Activity" });
    expect(within(list).getAllByRole("listitem")).toHaveLength(1);
    // An agent since deleted: by its handle.
    expect(within(list).getByText("@desk")).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "Delete “@desk: Used 1 tool”" }));
    expect(await screen.findByText(/cloud down/)).toBeTruthy();
    refuse = false;
    await userEvent.click(screen.getByRole("button", { name: "Delete “@desk: Used 1 tool”" }));
    expect(await screen.findByText("No activity from @desk.")).toBeTruthy();
    expect(screen.queryByText(/cloud down/)).toBeNull();
    expect(f.to("POST /api/v1/agent-tool-calls/delete").map((r) => r.body)).toEqual([{ ids: ["c2"] }, { ids: ["c2"] }]);
    // Back to the window: read again.
    f.set(CALLS, { calls: [used("c3", "desk", "2026-11-14T11:00:00Z", { tool: "browser_back" })] });
    act(() => {
      window.dispatchEvent(new Event("focus"));
    });
    expect(await screen.findByText("browser_back")).toBeTruthy();
  });
});
