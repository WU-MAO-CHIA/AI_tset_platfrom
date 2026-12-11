"""Store the optional ordered workflow configuration for a checklist."""

import sqlalchemy as sa
from alembic import op

revision = "d0a721b8f56c"
down_revision = "92b7f504da18"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("test_checklists", sa.Column("workflow_outputs", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("test_checklists", "workflow_outputs")
