"""Add case data sources and per-row execution results."""

import sqlalchemy as sa
from alembic import op

revision = "2cd76e0a4b31"
down_revision = "c9e4a1f2b6d8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("test_cases", sa.Column("db_test_data", sa.JSON(), nullable=True))
    op.add_column("case_results", sa.Column("data_iterations", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("case_results", "data_iterations")
    op.drop_column("test_cases", "db_test_data")
