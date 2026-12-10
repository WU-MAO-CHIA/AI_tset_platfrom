"""Register case number sequences in Alembic."""

import sqlalchemy as sa
from alembic import op

revision = "c9e4a1f2b6d8"
down_revision = "b3f5d7e9a1c2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "case_number_sequences",
        sa.Column("prefix", sa.String(100), primary_key=True),
        sa.Column("last_number", sa.Integer(), nullable=False, server_default="0"),
        if_not_exists=True,
    )


def downgrade() -> None:
    # Older releases also use this table. Preserve counters when rolling back.
    pass
