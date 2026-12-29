"""Keep resolved Agent actions terminal while allowing result updates."""

from alembic import op

revision = "20261229_mysql_03"
down_revision = "20261208_mysql_02"
branch_labels = None
depends_on = None


def upgrade():
    # Submit the entire compound statement through the driver (no CLI delimiter).
    op.execute("""
        CREATE TRIGGER trg_agent_action_status
        BEFORE UPDATE ON agent_pending_actions
        FOR EACH ROW
        BEGIN
            IF NOT (OLD.status <=> NEW.status) AND
               (OLD.status <> 'PENDING' OR NEW.status IS NULL OR
                NEW.status NOT IN ('CONFIRMED', 'REJECTED', 'EXPIRED')) THEN
                SIGNAL SQLSTATE '45000'
                    SET MESSAGE_TEXT = 'Invalid Agent action status transition';
            END IF;
        END
    """)


def downgrade():
    op.execute("DROP TRIGGER IF EXISTS trg_agent_action_status")
