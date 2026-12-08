"""Add Agent long-term memories, HITL pending actions, traces, and rolling summary."""

import sqlalchemy as sa
from alembic import op

revision = "20261208_0006"
down_revision = "20261205_0005"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("chat_sessions", sa.Column("rolling_summary", sa.Text(), nullable=True))
    op.add_column("chat_sessions", sa.Column("summary_until_message_id", sa.Integer(), nullable=True))

    op.create_table(
        "user_memories",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("category", sa.String(40), nullable=False, server_default="PREFERENCE"),
        sa.Column("memory_key", sa.String(120), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False, server_default="0.9"),
        sa.Column("source_session_id", sa.Integer(), sa.ForeignKey("chat_sessions.id", ondelete="SET NULL"), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP(6)")),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP(6)")),
        sa.UniqueConstraint("user_id", "memory_key", name="uq_user_memories_user_key"),
    )
    op.create_index("ix_user_memories_user_id", "user_memories", ["user_id"])

    op.create_table(
        "agent_pending_actions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("session_id", sa.Integer(), sa.ForeignKey("chat_sessions.id", ondelete="CASCADE"), nullable=True),
        sa.Column("message_id", sa.Integer(), sa.ForeignKey("chat_messages.id", ondelete="SET NULL"), nullable=True),
        sa.Column("tool_name", sa.String(80), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("payload_json", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(30), nullable=False, server_default="PENDING"),
        sa.Column("result_json", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP(6)")),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_agent_pending_actions_user_id", "agent_pending_actions", ["user_id"])
    op.create_index("ix_agent_pending_actions_session_id", "agent_pending_actions", ["session_id"])
    op.create_index("ix_agent_pending_actions_status", "agent_pending_actions", ["status"])

    op.create_table(
        "agent_traces",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("request_id", sa.String(64), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("session_id", sa.Integer(), sa.ForeignKey("chat_sessions.id", ondelete="SET NULL"), nullable=True),
        sa.Column("message_id", sa.Integer(), sa.ForeignKey("chat_messages.id", ondelete="SET NULL"), nullable=True),
        sa.Column("model_name", sa.String(120), nullable=True),
        sa.Column("steps_json", sa.JSON(), nullable=False),
        sa.Column("prompt_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("completion_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_ms", sa.Float(), nullable=False, server_default="0"),
        sa.Column("guardrail_triggered", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("status", sa.String(40), nullable=False, server_default="completed"),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP(6)")),
    )
    op.create_index("ix_agent_traces_request_id", "agent_traces", ["request_id"])
    op.create_index("ix_agent_traces_user_id", "agent_traces", ["user_id"])
    op.create_index("ix_agent_traces_session_id", "agent_traces", ["session_id"])


def downgrade():
    op.drop_table("agent_traces")
    op.drop_table("agent_pending_actions")
    op.drop_table("user_memories")
    op.drop_column("chat_sessions", "summary_until_message_id")
    op.drop_column("chat_sessions", "rolling_summary")
