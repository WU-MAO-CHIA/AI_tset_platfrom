"""Add scoped CI credentials and idempotent CI execution requests."""

import sqlalchemy as sa
from alembic import op

revision = "92b7f504da18"
down_revision = "513a0bed928c"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ci_tokens",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("checklist_id", sa.String(36), sa.ForeignKey("test_checklists.id", ondelete="CASCADE"), nullable=False),
        sa.Column("token_hash", sa.String(64), unique=True, nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_ci_tokens_checklist_id", "ci_tokens", ["checklist_id"])
    op.add_column("execution_records", sa.Column("ci_token_id", sa.String(36), nullable=True))
    op.add_column("execution_records", sa.Column("ci_request_key", sa.String(128), nullable=True))
    op.create_index("ix_execution_ci_request", "execution_records", ["ci_token_id", "ci_request_key"], unique=True)


def downgrade() -> None:
    op.drop_index("ix_execution_ci_request", table_name="execution_records")
    op.drop_column("execution_records", "ci_request_key")
    op.drop_column("execution_records", "ci_token_id")
    op.drop_table("ci_tokens")
