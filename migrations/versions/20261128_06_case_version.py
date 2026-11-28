"""Add an optimistic concurrency version to investigation cases.

Revision ID: 20261128_06
Revises: 20261108_05
"""

from alembic import op
import sqlalchemy as sa


revision = "20261128_06"
down_revision = "20261108_05"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # The initial revision uses current metadata for fresh installations, so
    # the column may already exist when all migrations run from scratch.
    columns = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("investigation_cases")}
    if "version" not in columns:
        op.add_column("investigation_cases", sa.Column("version", sa.Integer(), nullable=False, server_default="1"))


def downgrade() -> None:
    columns = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("investigation_cases")}
    if "version" in columns:
        with op.batch_alter_table("investigation_cases") as batch:
            batch.drop_column("version")
