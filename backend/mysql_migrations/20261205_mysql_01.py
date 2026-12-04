"""Create the standalone MySQL 8.4 course schema."""

from pathlib import Path

from alembic import op
from sqlalchemy import text

revision = "20261205_mysql_01"
down_revision = None
branch_labels = None
depends_on = None

SCHEMA = Path(__file__).with_name("0001_schema.sql")


def upgrade():
    for statement in SCHEMA.read_text(encoding="utf-8").split(";"):
        if statement.strip():
            op.execute(text(statement))


def downgrade():
    for table in (
        "knowledge_audit_logs", "rule_source_maps", "health_condition_mappings",
        "disease_food_rules", "chat_messages", "chat_sessions", "app_messages",
        "health_conditions", "meals", "food_items", "knowledge_sources", "diseases",
        "food_categories", "users",
    ):
        op.drop_table(table)
