"""Track Robot Framework script revisions and the content used for runs."""

import sqlalchemy as sa
from alembic import op

revision = "f7290a39bdd6"
down_revision = "e6792d1a90c4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "robot_script_revisions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("test_case_id", sa.String(36), sa.ForeignKey("test_cases.id", ondelete="CASCADE"), nullable=False),
        sa.Column("rf_code", sa.Text(), nullable=True),
        sa.Column("saved_by", sa.String(100), nullable=True),
        sa.Column("action", sa.String(20), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_robot_script_revisions_test_case_id", "robot_script_revisions", ["test_case_id"])
    op.execute(
        "INSERT INTO robot_script_revisions (test_case_id, rf_code, saved_by, action, created_at) "
        "SELECT test_case_id, rf_code, saved_by, 'baseline', updated_at FROM robot_scripts"
    )
    op.add_column("case_results", sa.Column("script_sha256", sa.String(64), nullable=True))


def downgrade() -> None:
    op.drop_column("case_results", "script_sha256")
    op.drop_table("robot_script_revisions")
