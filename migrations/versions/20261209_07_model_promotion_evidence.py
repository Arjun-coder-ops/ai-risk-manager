"""Persist model promotion evidence with each release."""

from alembic import op
import sqlalchemy as sa


revision = "20261209_07"
down_revision = "20261128_06"
branch_labels = None
depends_on = None


def upgrade() -> None:
    columns = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("model_versions")}
    if "evaluation_metrics" not in columns:
        op.add_column("model_versions", sa.Column("evaluation_metrics", sa.JSON(), nullable=True))


def downgrade() -> None:
    columns = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("model_versions")}
    if "evaluation_metrics" in columns:
        with op.batch_alter_table("model_versions") as batch:
            batch.drop_column("evaluation_metrics")
