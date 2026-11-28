"""What the person's AI apps did with their agents (2026-11-28, the person's call), for the
Activity page: **each tool an AI app runs through one of the person's agents** — through Wysebee
Assistant's ``call_agent_read_tool`` / ``call_agent_tool`` (apps/cloud/agent_mcp.py) or a page's
``wysebee.callTool`` (apps/cloud/page_tools.py) — is kept as one :class:`AgentToolCall`: the
agent, the tool, its arguments as sent and how it ended:

- ``ok`` — the tool answered;
- ``failed`` — it answered with an error (an extension declining an action among them), raised,
  or its result was too big to send back;
- ``refused`` — Wysebee did not run it: an unknown tool, the wrong one of the two call tools,
  arguments too long, an agent turned off for AI apps, the deployment's policy, a page's limit;
- ``timed_out`` — it did not answer in time.

**Not notifications**: they never light the Activity badge (no unread state) — an AI app may
make hundreds of calls — and the Activity page groups an agent's calls made close together
into one run, each call's tool, arguments and outcome inside it (ui/app/src/components/ActivityView.tsx).

**Never secrets**: an argument whose key looks like a password, token, API key, cookie or other
credential is kept as :data:`REDACTED`, as is a bearer token inside any text; long text, long
lists and deep nesting are cut (:func:`redact`). The result is not kept — only, for a call that
did not answer, why, cut to :data:`DETAIL_MAX` characters.

Calls naming no agent of the person's are not kept (there is no agent to show them under). A
person keeps their newest :data:`KEEP` (500), none older than :data:`KEEP_DAYS` (30 days):
older ones go as new ones come, in batches (:data:`TRIM_SLACK`). Recording is best
effort: a database that cannot be written logs a warning and the AI app still gets its answer.

- ``GET /agent-tool-calls?limit=`` — ``{calls: [{id, agent, tool, arguments, outcome, detail,
  source, created_at}]}``, newest first, at most :data:`LIST_MAX`, none older than :data:`KEEP_DAYS` days.
- ``POST /agent-tool-calls/delete`` ``{ids}`` — those are gone: ``{deleted: n}``.
"""

import json
import logging
import re
import uuid
from typing import Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select, text

from apps.cloud.agent_chat.tools import Output
from apps.cloud.auth import User, current_user
from apps.cloud.models import AgentToolCall, UserAgent

logger = logging.getLogger("wysebee.cloud.agent_activity")

router = APIRouter(prefix="/v1", tags=["Activity"])

OK, FAILED, REFUSED, TIMED_OUT = "ok", "failed", "refused", "timed_out"
AI_APP, PAGE = "ai_app", "page"

# A person keeps their newest KEEP calls, none older than KEEP_DAYS days. Beyond KEEP, the
# oldest go only once TRIM_SLACK more have come, so most calls are a plain insert.
KEEP = 500
KEEP_DAYS = 30
TRIM_SLACK = 100
LIST_MAX = 500
DETAIL_MAX = 500
TOOL_MAX = 200

REDACTED = "[redacted]"
# A key naming a secret: password, passwd, passphrase, secret, token (access_token, csrfToken …),
# api key, access key, private key, cookie, authorization, credential(s), session id, OTP, CVV/CVC,
# card number.
SECRET_KEY = re.compile(
    r"pass(word|wd|phrase)|^pass$|^pwd$|secret|token|api[-_ ]?key|access[-_ ]?key|private[-_ ]?key|cookie"
    r"|authori[sz]ation|^auth$|credential|session[-_ ]?(id|key)|^otp$|one[-_ ]?time[-_ ]?code|^cvv$|^cvc$|card[-_ ]?number",
    re.IGNORECASE,
)
BEARER = re.compile(r"\b(Bearer|Basic)\s+[A-Za-z0-9._~+/=-]+", re.IGNORECASE)
STRING_MAX = 300
ITEMS_MAX = 30
DEPTH_MAX = 5
# The whole of the arguments kept, as JSON: beyond it, kept as that much of its text.
ARGUMENTS_MAX = 4000


def _cut(text: str, limit: int) -> str:
    return text if len(text) <= limit else f"{text[:limit]}… (+{len(text) - limit} characters)"


def _value(value: Any, depth: int) -> Any:
    if isinstance(value, str):
        return _cut(BEARER.sub(lambda m: f"{m.group(1)} {REDACTED}", value), STRING_MAX)
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if depth >= DEPTH_MAX:
        return "…"
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for n, (key, item) in enumerate(value.items()):
            if n == ITEMS_MAX:
                out["…"] = f"+{len(value) - ITEMS_MAX} more"
                break
            key = str(key)
            # A number or a flag is no secret (max_tokens: 100); empty text hides nothing.
            secret = SECRET_KEY.search(key) and item not in (None, "") and not isinstance(item, (bool, int, float))
            out[key] = REDACTED if secret else _value(item, depth + 1)
        return out
    if isinstance(value, (list, tuple)):
        items = [_value(item, depth + 1) for item in value[:ITEMS_MAX]]
        return items + [f"… +{len(value) - ITEMS_MAX} more"] if len(value) > ITEMS_MAX else items
    return _cut(str(value), STRING_MAX)


def redact(arguments: Any) -> Any:
    """The arguments as the Activity page shows them: secrets as :data:`REDACTED`, long text,
    lists and nesting cut, the whole at most :data:`ARGUMENTS_MAX` characters of JSON."""
    out = _value(arguments, 0)
    text = json.dumps(out, ensure_ascii=False)
    return out if len(text) <= ARGUMENTS_MAX else _cut(text, ARGUMENTS_MAX)


def outcome_of(out: Output) -> tuple[str, str | None]:
    """How a tool's answer ended, and why when it failed."""
    return (FAILED, out.text) if out.is_error else (OK, None)


def _cutoff() -> Any:
    """The oldest a call kept may be: :data:`KEEP_DAYS` days ago, by the database's clock."""
    return func.now() - text(f"interval '{int(KEEP_DAYS)} days'")


async def record(
    state: Any, user_id: str, agent: Any, tool: Any, arguments: Any, outcome: str, detail: str | None = None, source: str = AI_APP
) -> None:
    """Keep one call through the person's agent @``agent`` (by handle; none such: not kept),
    then dropping their calls older than :data:`KEEP_DAYS` days and, once they have
    :data:`TRIM_SLACK` more than :data:`KEEP`, their oldest beyond it. Never raises."""
    from apps.cloud import agents

    if not isinstance(agent, str) or not agent.strip():
        return
    name = tool if isinstance(tool, str) and tool.strip() else "(no tool named)"
    try:
        async with state.db.sessionmaker() as session:
            row = await agents.stored(session, user_id, agent)
            if row is None:
                return
            session.add(AgentToolCall(
                id=uuid.uuid4().hex, user_id=user_id, agent_id=row.agent_id, tool=name.strip()[:TOOL_MAX],
                arguments=redact(arguments if arguments is not None else {}), outcome=outcome,
                detail=_cut(detail, DETAIL_MAX) if detail else None, source=source,
            ))
            await session.flush()
            # Both by the (user_id, created_at) index: usually nothing to delete.
            await session.execute(delete(AgentToolCall).where(AgentToolCall.user_id == user_id, AgentToolCall.created_at < _cutoff()))
            held = await session.scalar(select(func.count()).select_from(AgentToolCall).where(AgentToolCall.user_id == user_id))
            if (held or 0) > KEEP + TRIM_SLACK:
                kept = select(AgentToolCall.id).where(AgentToolCall.user_id == user_id).order_by(AgentToolCall.created_at.desc(), AgentToolCall.id.desc()).limit(KEEP)
                await session.execute(delete(AgentToolCall).where(AgentToolCall.user_id == user_id, AgentToolCall.id.not_in(kept)))
            await session.commit()
    except Exception as exc:  # noqa: BLE001 — a record must never cost the AI app its answer
        logger.warning("agent_tool_call_record_failed: %s", type(exc).__name__)


@router.get("/agent-tool-calls")
async def list_calls(request: Request, limit: int = 200, user: User = Depends(current_user)) -> dict[str, Any]:
    limit = max(1, min(limit, LIST_MAX))
    async with request.app.state.db.sessionmaker() as session:
        rows = (await session.execute(
            select(AgentToolCall, UserAgent.name).join(UserAgent, UserAgent.agent_id == AgentToolCall.agent_id)
            .where(AgentToolCall.user_id == user.sub, AgentToolCall.created_at >= _cutoff())
            .order_by(AgentToolCall.created_at.desc(), AgentToolCall.id.desc()).limit(limit)
        )).all()
    return {"calls": [
        {
            "id": call.id, "agent": name, "tool": call.tool, "arguments": call.arguments, "outcome": call.outcome,
            "detail": call.detail, "source": call.source, "created_at": call.created_at.isoformat(),
        }
        for call, name in rows
    ]}


class Delete(BaseModel):
    ids: list[str] = Field(max_length=LIST_MAX)


@router.post("/agent-tool-calls/delete")
async def delete_calls(body: Delete, request: Request, user: User = Depends(current_user)) -> dict[str, int]:
    async with request.app.state.db.sessionmaker() as session:
        done = await session.execute(delete(AgentToolCall).where(AgentToolCall.user_id == user.sub, AgentToolCall.id.in_(body.ids)))
        await session.commit()
    return {"deleted": int(done.rowcount or 0)}  # type: ignore[attr-defined]
