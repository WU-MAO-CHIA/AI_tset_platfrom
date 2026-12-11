"""Index completed checklist runs by date for quality metrics."""

from alembic import op

revision = "a817bc33935f"
down_revision = "f7290a39bdd6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index("ix_execution_quality_window", "execution_records", ["execution_type", "finished_at"])


def downgrade() -> None:
    op.drop_index("ix_execution_quality_window", table_name="execution_records")
