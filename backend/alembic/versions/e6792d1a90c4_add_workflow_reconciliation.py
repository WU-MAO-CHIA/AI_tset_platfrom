"""Store optional transaction reconciliation configuration and results."""

import sqlalchemy as sa
from alembic import op

revision = "e6792d1a90c4"
down_revision = "d0a721b8f56c"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("test_checklists", sa.Column("workflow_reconciliation", sa.JSON(), nullable=True))
    op.add_column("execution_records", sa.Column("reconciliation", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("execution_records", "reconciliation")
    op.drop_column("test_checklists", "workflow_reconciliation")
