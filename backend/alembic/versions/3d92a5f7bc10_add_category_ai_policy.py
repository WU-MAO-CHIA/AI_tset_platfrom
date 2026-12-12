"""Control AI processing per system category."""

import sqlalchemy as sa
from alembic import op

revision = "3d92a5f7bc10"
down_revision = "e6da1db9a3e8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("system_categories", sa.Column("ai_policy", sa.String(20), nullable=False, server_default="inherit"))
    op.add_column("system_categories", sa.Column("ollama_model", sa.String(160), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("system_categories") as batch:
        batch.drop_column("ollama_model")
        batch.drop_column("ai_policy")
