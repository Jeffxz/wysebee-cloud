"""Each tool an AI app runs through one of the person's agents, kept for the Activity page
(apps/cloud/agent_activity.py): through Wysebee Assistant's call tools (apps/cloud/agent_mcp.py)
and a page's wysebee.callTool (apps/cloud/page_tools.py), refused, failed and timed-out ones
too, with secrets redacted. The database tests are skipped without WYSEBEE_TEST_DATABASE_URL."""

import asyncio
import logging

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from apps.cloud import agent_activity, agent_mcp, browser_links
from apps.cloud.agent_activity import REDACTED, redact
from apps.cloud.agent_chat.tools import Output
from apps.cloud.extensions import Refusal
from tests.cloud_agent_fixtures import _agent, _agents, client, me  # noqa: F401 — fixtures
from tests.conftest import needs_db
from tests.test_agent_mcp import PLAIN, _call, _signed
from tests.test_cloud_agent_browser import _paired
from tests.test_cloud_agent_mac import _skill
from tests.test_workspace_assistant import _page, _run

# --- what is kept of the arguments -----------------------------------------------------------


def test_secrets_are_redacted_wherever_they_are():
    sent = {
        "url": "https://example.com",
        "password": "hunter2",
        "API_KEY": "sk-1",
        "csrfToken": "abc",
        "headers": {"Authorization": "Bearer xyz", "Cookie": "sid=1", "Accept": "text/html"},
        "fields": [{"name": "user", "pass": "p"}, {"client_secret": "s"}],
        "note": "send it with Bearer abc.def-123 please",
        "session_id": "s1",
        "card_number": "4242",
    }
    assert redact(sent) == {
        "url": "https://example.com",
        "password": REDACTED,
        "API_KEY": REDACTED,
        "csrfToken": REDACTED,
        "headers": {"Authorization": REDACTED, "Cookie": REDACTED, "Accept": "text/html"},
        "fields": [{"name": "user", "pass": REDACTED}, {"client_secret": REDACTED}],
        "note": f"send it with Bearer {REDACTED} please",
        "session_id": REDACTED,
        "card_number": REDACTED,
    }


def test_numbers_flags_and_empty_values_are_no_secret():
    # max_tokens names a token but holds a number; an empty password hides nothing.
    assert redact({"max_tokens": 100, "remember_token": True, "password": "", "token": None, "author": "Ann", "compass": "N"}) == {
        "max_tokens": 100, "remember_token": True, "password": "", "token": None, "author": "Ann", "compass": "N",
    }


def test_long_values_lists_and_nesting_are_cut():
    assert redact({"text": "x" * 310})["text"] == "x" * 300 + "… (+10 characters)"
    listed = redact(list(range(35)))
    assert listed[:30] == list(range(30)) and listed[30:] == ["… +5 more"]
    keyed = redact({f"k{n}": n for n in range(32)})
    assert len(keyed) == 31 and keyed["…"] == "+2 more"
    deep = redact({"a": {"b": {"c": {"d": {"e": {"f": 1}}}}}})
    assert deep == {"a": {"b": {"c": {"d": {"e": "…"}}}}}
    # Not JSON: shown as text.
    assert redact({"when": object})["when"] == str(object) and redact((1, 2.5, None)) == [1, 2.5, None]
    # The whole too long: kept as that much of its JSON text.
    whole = redact({f"k{n}": "y" * 290 for n in range(20)})
    assert isinstance(whole, str) and whole.startswith('{"k0": "yyy') and whole.endswith("characters)")


def test_how_a_tool_ended():
    assert agent_activity.outcome_of(Output("fine")) == ("ok", None)
    assert agent_activity.outcome_of(Output("no", True)) == ("failed", "no")


def test_a_record_that_cannot_be_written_never_costs_the_answer(caplog, monkeypatch):
    monkeypatch.setattr(agent_activity.logger, "disabled", False)

    class Broken:
        def sessionmaker(self):
            raise ConnectionError("database down")

    state = type("State", (), {"db": Broken()})()
    caplog.set_level(logging.WARNING)
    asyncio.run(agent_activity.record(state, "someone", "desk", "t", {}, "ok"))
    assert "agent_tool_call_record_failed: ConnectionError" in caplog.text
    # No agent named: nothing to show it under, nothing tried.
    caplog.clear()
    for agent in (None, " ", 3):
        asyncio.run(agent_activity.record(state, "someone", agent, "t", {}, "ok"))
    assert caplog.text == ""


# --- through Wysebee Assistant ---------------------------------------------------------------


def _calls(client: TestClient, me: dict[str, str]) -> list[dict]:  # noqa: F811
    r = client.get("/api/v1/agent-tool-calls", headers=me)
    assert r.status_code == 200
    return r.json()["calls"]


def _seen(client: TestClient, me: dict[str, str]) -> list[tuple]:  # noqa: F811
    """Oldest first: (agent, tool, arguments, outcome, source)."""
    return [(c["agent"], c["tool"], c["arguments"], c["outcome"], c["source"]) for c in reversed(_calls(client, me))]


@needs_db
def test_every_call_through_an_agent_is_kept_with_its_outcome(client: TestClient, me: dict[str, str]):  # noqa: F811
    auth = _signed(client, me)
    _skill(client, me, "plain", PLAIN)
    _agent(client, me, "desk", {"label": "Desk", "skills": ["plain"]})
    # Looking is not using: not kept.
    _call(client, auth, "list_agents", {})
    _call(client, auth, "list_agent_tools", {"agent": "desk"})
    assert _calls(client, me) == []
    assert not _call(client, auth, "call_agent_read_tool", {"agent": "@desk", "tool": "load_skill", "arguments": {"name": "plain", "token": "t0k"}})["isError"]
    # Failed: the tool said so.
    assert _call(client, auth, "call_agent_read_tool", {"agent": "desk", "tool": "load_skill", "arguments": {"name": "gone"}})["isError"]
    # Refused: no such tool, the wrong call tool either way.
    assert _call(client, auth, "call_agent_tool", {"agent": "desk", "tool": "nope"})["isError"]
    assert _call(client, auth, "call_agent_tool", {"agent": "desk", "tool": "load_skill", "arguments": {"name": "plain"}})["isError"]
    assert _call(client, auth, "call_agent_read_tool", {"agent": "desk", "tool": "send_notification", "arguments": {"title": "Hi"}})["isError"]
    # Acting: kept, its notification sent.
    assert not _call(client, auth, "call_agent_tool", {"agent": "desk", "tool": "send_notification", "arguments": {"title": "Hi"}})["isError"]
    # No agent of the person's: nothing to show it under.
    assert _call(client, auth, "call_agent_tool", {"agent": "nobody", "tool": "x"})["isError"]
    assert _call(client, auth, "call_agent_tool", {"tool": "x"})["isError"]
    assert _seen(client, me) == [
        ("desk", "load_skill", {"name": "plain", "token": REDACTED}, "ok", "ai_app"),
        ("desk", "load_skill", {"name": "gone"}, "failed", "ai_app"),
        ("desk", "nope", {}, "refused", "ai_app"),
        ("desk", "load_skill", {"name": "plain"}, "refused", "ai_app"),
        ("desk", "send_notification", {"title": "Hi"}, "refused", "ai_app"),
        ("desk", "send_notification", {"title": "Hi"}, "ok", "ai_app"),
    ]
    calls = _calls(client, me)
    assert calls[0]["detail"] is None and calls[1]["detail"] == agent_mcp.USE_WRITE.format(tool="send_notification")
    assert calls[3]["detail"] == agent_mcp.UNKNOWN_TOOL.format(name="desk", tool="nope")
    # Never unread: the Activity badge is the notifications' alone.
    assert client.get("/api/v1/notifications/unread", headers=me).json() == {"unread": 1}
    # Another person sees none of them.
    assert _calls(client, {"X-Test-User": "someone-else"}) == []


@needs_db
def test_refused_before_it_ran_kept_too(client: TestClient, me: dict[str, str], monkeypatch):  # noqa: F811
    auth = _signed(client, me)
    _skill(client, me, "plain", PLAIN)
    _agent(client, me, "desk", {"label": "Desk", "skills": ["plain"]})
    read = {"agent": "desk", "tool": "load_skill", "arguments": {"name": "plain"}}
    # Arguments too long.
    monkeypatch.setattr(client.app.state.settings, "mcp_arguments_max_chars", 10)
    assert _call(client, auth, "call_agent_read_tool", read)["isError"]
    monkeypatch.setattr(client.app.state.settings, "mcp_arguments_max_chars", 100_000)
    # Turned off for AI apps.
    client.put("/api/v1/mcp/agents/desk", json={"exposed": False}, headers=me)
    assert _call(client, auth, "call_agent_read_tool", read)["isError"]
    client.put("/api/v1/mcp/agents/desk", json={"exposed": True}, headers=me)
    # The deployment's policy: the agent's tool kept as refused, a page tool not (no agent).
    policy = client.app.state.policy

    class No:
        async def may_use(self, session, user_id):
            return Refusal(402, "plan", "Your plan has ended.")

    client.app.state.policy = No()
    try:
        assert _call(client, auth, "call_agent_read_tool", read)["content"][0]["text"] == "Your plan has ended."
        assert _call(client, auth, "read_document", {})["isError"]
    finally:
        client.app.state.policy = policy
    # Wysebee Cloud failing to find the agent: kept as failed.

    async def broken(*_a, **_k):
        raise RuntimeError("down")

    monkeypatch.setattr(agent_mcp, "_agent", broken)
    assert _call(client, auth, "call_agent_read_tool", read)["isError"]
    assert _call(client, auth, "list_agent_tools", {"agent": "desk"})["isError"]
    calls = list(reversed(_calls(client, me)))
    assert [(c["tool"], c["outcome"]) for c in calls] == [("load_skill", "refused")] * 3 + [("load_skill", "failed")]
    assert [c["detail"] for c in calls] == [
        "The arguments are too long: at most 10 characters.",
        agent_mcp.TURNED_OFF.format(name="desk"),
        "Your plan has ended.",
        agent_mcp.FAILED.format(what="call_agent_read_tool", error="RuntimeError"),
    ]


@needs_db
def test_a_call_that_raised_timed_out_or_answered_too_much_is_kept(client: TestClient, me: dict[str, str], monkeypatch):  # noqa: F811
    from apps.cloud.agent_chat.toolbox import Toolbox

    auth = _signed(client, me)
    _skill(client, me, "plain", PLAIN)
    _agent(client, me, "desk", {"label": "Desk", "skills": ["plain"]})
    answers: list = []

    async def run(self, call):
        what = answers.pop(0)
        if isinstance(what, BaseException):
            raise what
        if what == "slow":
            await asyncio.sleep(2)
        return what

    monkeypatch.setattr(Toolbox, "run", run)
    settings = client.app.state.settings
    read = {"agent": "desk", "tool": "load_skill", "arguments": {"name": "plain"}}
    answers.append(RuntimeError("boom"))
    assert _call(client, auth, "call_agent_read_tool", read)["isError"]
    monkeypatch.setattr(settings, "mcp_call_wait_seconds", 0.1)
    monkeypatch.setattr(settings, "mcp_keepalive_seconds", 0.05)
    answers.append("slow")
    assert _call(client, auth, "call_agent_read_tool", read)["isError"]
    monkeypatch.setattr(settings, "mcp_call_wait_seconds", 30)
    monkeypatch.setattr(settings, "mcp_result_max_bytes", 5)
    answers.append(Output("far too long"))
    assert _call(client, auth, "call_agent_read_tool", read)["isError"]
    calls = list(reversed(_calls(client, me)))
    assert [(c["outcome"], c["detail"]) for c in calls] == [
        ("failed", agent_mcp.FAILED.format(what="@desk's tool load_skill", error="RuntimeError")),
        ("timed_out", agent_mcp.TIMED_OUT.format(seconds=0.1)),
        ("failed", agent_mcp.TOO_BIG),
    ]


# --- through a page ----------------------------------------------------------------------------


@needs_db
def test_a_pages_calls_are_kept_as_the_pages(client: TestClient, me: dict[str, str], monkeypatch):  # noqa: F811
    from apps.cloud import page_tools
    from apps.cloud.agent_chat.toolbox import Toolbox

    async def link(*_a, **_k):
        return {"ok": True, "result": {"text": "ok"}}

    monkeypatch.setattr(browser_links, "run_op", link)
    _paired(client, me, "Scout")
    page = _page(client, me)
    # Asked of the person first: not a call yet.
    assert _run(client, me, page, "browser_snapshot").status_code == 403
    assert _calls(client, me) == []
    assert _run(client, me, page, "browser_snapshot", allow="always").status_code == 200
    _run(client, me, page, "nope")
    _run(client, me, page, "x", agent="nobody")
    monkeypatch.setattr(page_tools, "RATE_PER_MINUTE", 1)
    assert _run(client, me, page, "browser_snapshot").status_code == 429
    monkeypatch.setattr(page_tools, "RATE_PER_MINUTE", 1000)
    settings = client.app.state.settings
    monkeypatch.setattr(settings, "mcp_arguments_max_chars", 10)
    assert _run(client, me, page, "browser_snapshot", arguments={"x": "y" * 20}).json()["is_error"]
    monkeypatch.setattr(settings, "mcp_arguments_max_chars", 100_000)
    answers: list = []

    async def run(self, call):
        what = answers.pop(0)
        if isinstance(what, BaseException):
            raise what
        if what == "slow":
            await asyncio.sleep(1)
        return what

    monkeypatch.setattr(Toolbox, "run", run)
    answers.append(RuntimeError("down"))
    _run(client, me, page, "browser_snapshot")
    answers.append(Output("declined by the extension", True))
    _run(client, me, page, "browser_snapshot")
    monkeypatch.setattr(settings, "mcp_call_wait_seconds", 0.05)
    answers.append("slow")
    _run(client, me, page, "browser_snapshot")
    monkeypatch.setattr(settings, "mcp_result_max_bytes", 5)
    answers.append(Output("far too long"))
    _run(client, me, page, "browser_snapshot")
    calls = list(reversed(_calls(client, me)))
    assert {c["source"] for c in calls} == {"page"} and {c["agent"] for c in calls} == {"scout"}
    assert [(c["tool"], c["outcome"]) for c in calls] == [
        ("browser_snapshot", "ok"), ("nope", "refused"), ("browser_snapshot", "refused"), ("browser_snapshot", "refused"),
        ("browser_snapshot", "failed"), ("browser_snapshot", "failed"), ("browser_snapshot", "timed_out"), ("browser_snapshot", "failed"),
    ]
    assert calls[0]["arguments"] == {} and calls[0]["detail"] is None and calls[5]["detail"] == "declined by the extension"


# --- the list ------------------------------------------------------------------------------------


@needs_db
def test_the_newest_are_kept_deleted_by_id_and_with_their_agent(client: TestClient, me: dict[str, str], monkeypatch, migrated_db_url):  # noqa: F811
    user = me["X-Test-User"]
    _agent(client, me, "desk", {"label": "Desk"})
    state = client.app.state
    monkeypatch.setattr(agent_activity, "KEEP", 3)
    monkeypatch.setattr(agent_activity, "TRIM_SLACK", 2)

    async def some(n: int) -> None:
        for k in range(n):
            await agent_activity.record(state, user, "desk", f"t{k}", {"n": k}, "ok")

    # Up to KEEP + TRIM_SLACK, nothing goes: the oldest go in a batch.
    client.portal.call(some, 5)
    assert len(_calls(client, me)) == 5

    async def wysebee() -> None:
        # Wysebee's own, made when it has no row yet.
        await agent_activity.record(state, user, "wysebee", "send_notification", None, "ok")

    client.portal.call(wysebee)
    calls = _calls(client, me)
    assert [c["tool"] for c in calls] == ["send_notification", "t4", "t3"] and calls[0]["arguments"] == {}
    assert len(client.get("/api/v1/agent-tool-calls?limit=1", headers=me).json()["calls"]) == 1
    # Deleted by id, the person's own only.
    other = client.post("/api/v1/agent-tool-calls/delete", json={"ids": [calls[1]["id"]]}, headers={"X-Test-User": "someone-else"})
    assert other.json() == {"deleted": 0}
    assert client.post("/api/v1/agent-tool-calls/delete", json={"ids": [calls[1]["id"], "nope"]}, headers=me).json() == {"deleted": 1}
    assert [c["tool"] for c in _calls(client, me)] == ["send_notification", "t3"]
    # Gone with their agent.
    desk = _agents(client, me)["desk"]
    assert client.delete(f"/api/v1/agents/{desk}", headers=me).status_code in (200, 204)
    assert [c["agent"] for c in _calls(client, me)] == ["wysebee"]
    with create_engine(migrated_db_url).connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM agent_tool_calls WHERE user_id = :u"), {"u": user}).scalar() == 1


@needs_db
def test_none_older_than_thirty_days_is_shown_or_kept(client: TestClient, me: dict[str, str], migrated_db_url):  # noqa: F811
    user = me["X-Test-User"]
    _agent(client, me, "desk", {"label": "Desk"})
    state = client.app.state

    async def one(tool: str) -> None:
        await agent_activity.record(state, user, "desk", tool, {}, "ok")

    client.portal.call(one, "old")
    client.portal.call(one, "recent")
    engine = create_engine(migrated_db_url)

    def age(tool: str, days: int) -> None:
        with engine.begin() as conn:
            conn.execute(text(f"UPDATE agent_tool_calls SET created_at = now() - interval '{days} days' WHERE user_id = :u AND tool = :t"), {"u": user, "t": tool})

    def held() -> list[str]:
        with engine.connect() as conn:
            return sorted(r.tool for r in conn.execute(text("SELECT tool FROM agent_tool_calls WHERE user_id = :u"), {"u": user}))

    try:
        age("old", 31)
        age("recent", 29)
        # Past thirty days: not shown, even before it goes.
        assert [c["tool"] for c in _calls(client, me)] == ["recent"] and held() == ["old", "recent"]
        # Gone with the next call.
        client.portal.call(one, "new")
        assert held() == ["new", "recent"]
    finally:
        engine.dispose()
