"""agent tool calls: each tool an AI app runs through an agent, for the Activity page

The person's call (2026-11-28): whenever an AI app uses one of the person's agents, the
Activity page shows it — which agent, which tool, with what arguments (secrets redacted, long
values cut) and how it ended, refused and failed calls too (apps/cloud/agent_activity.py). One
row per call, deleted with its agent; a person keeps their newest 500, none older than 30 days.

Revision ID: 0089
Revises: 0088
Create Date: 2026-11-28 20:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision: str = '0089'
down_revision: str | None = '0088'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "agent_tool_calls",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("user_id", sa.String(255), nullable=False),
        sa.Column("agent_id", UUID(as_uuid=False), sa.ForeignKey("user_agents.agent_id", ondelete="CASCADE"), nullable=False),
        sa.Column("tool", sa.String(200), nullable=False),
        sa.Column("arguments", JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("outcome", sa.String(20), nullable=False),
        sa.Column("detail", sa.Text(), nullable=True),
        sa.Column("source", sa.String(20), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_agent_tool_calls_user", "agent_tool_calls", ["user_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_agent_tool_calls_user", table_name="agent_tool_calls")
    op.drop_table("agent_tool_calls")
