"""Add Agent memories, HITL pending actions, execution traces, and rolling summary for MySQL 8.4."""

from pathlib import Path

from alembic import op
from sqlalchemy import text

revision = "20261208_mysql_02"
down_revision = "20261205_mysql_01"
branch_labels = None
depends_on = None

SCHEMA = Path(__file__).with_name("0002_agent_runtime_memory_trace.sql")


def upgrade():
    for statement in SCHEMA.read_text(encoding="utf-8").split(";"):
        if statement.strip():
            op.execute(text(statement))


def downgrade():
    for table in ("agent_traces", "agent_pending_actions", "user_memories"):
        op.drop_table(table)
    op.drop_column("chat_sessions", "summary_until_message_id")
    op.drop_column("chat_sessions", "rolling_summary")
