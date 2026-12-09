"""Add the monitoring alert notification outbox."""

from alembic import op
import sqlalchemy as sa


revision = "20261210_08"
down_revision = "20261209_07"
branch_labels = None
depends_on = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if "monitoring_notifications" in inspector.get_table_names():
        return
    op.create_table(
        "monitoring_notifications",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("organization_id", sa.String(length=36), nullable=False),
        sa.Column("model_version", sa.String(length=128), nullable=False),
        sa.Column("metric_name", sa.String(length=128), nullable=False),
        sa.Column("severity", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("attempt_count", sa.Integer(), nullable=False),
        sa.Column("last_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.String(length=512), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("status IN ('PENDING', 'DELIVERED', 'FAILED')", name="ck_monitoring_notification_status"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_monitoring_notifications_organization_id", "monitoring_notifications", ["organization_id"])
    op.create_index("ix_monitoring_notifications_model_version", "monitoring_notifications", ["model_version"])
    op.create_index("ix_monitoring_notifications_status", "monitoring_notifications", ["status"])


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if "monitoring_notifications" not in inspector.get_table_names():
        return
    op.drop_index("ix_monitoring_notifications_status", table_name="monitoring_notifications")
    op.drop_index("ix_monitoring_notifications_model_version", table_name="monitoring_notifications")
    op.drop_index("ix_monitoring_notifications_organization_id", table_name="monitoring_notifications")
    op.drop_table("monitoring_notifications")
