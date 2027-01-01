"""Retire the optional checklist workflow without touching execution history."""

from alembic import op
import sqlalchemy as sa

revision = "3e58e1cf47ab"
down_revision = "d0a721b8f56c"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_column("test_checklists", "workflow_outputs")


def downgrade() -> None:
    op.add_column("test_checklists", sa.Column("workflow_outputs", sa.JSON(), nullable=True))
