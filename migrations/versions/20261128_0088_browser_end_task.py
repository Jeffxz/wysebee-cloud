"""browser end task: the browser_end_task op

The Wysebee Agent extension gained ``browser_end_task`` (2026-11-28): the AI app calls it once
its whole task is over, and the extension takes away what the agent left showing — the red
dot on every tab it was drawn on, the debugger's bar — while Wysebee leaves a notification
from the agent on the Activity page (apps/cloud/agent_chat/browser.py ``end_task``). So the
Chrome type's row gains the op (the cloud relays only ops a type lists) — added once, left as
an admin set it otherwise. The downgrade takes it away.

Revision ID: 0088
Revises: 0087
Create Date: 2026-11-28 18:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '0088'
down_revision: str | None = '0087'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CHROME = "wysebee-browser-chrome"
OP = "browser_end_task"


def upgrade() -> None:
    op.execute(
        sa.text(
            "UPDATE agent_types SET ops = ops || jsonb_build_array(CAST(:item AS text)), updated_at = now() "
            "WHERE key = :key AND NOT ops ? :item"
        ).bindparams(key=CHROME, item=OP)
    )


def downgrade() -> None:
    op.execute(sa.text("UPDATE agent_types SET ops = ops - CAST(:item AS text), updated_at = now() WHERE key = :key").bindparams(key=CHROME, item=OP))
