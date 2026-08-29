"""workspace snapshots: the prepared My UNBIFY payload, built in the
background and read instantly on page open

Revision ID: 0017_workspace_snapshot
Revises: 0016_decision_feature_version
"""
from alembic import op
import sqlalchemy as sa

revision = "0017_workspace_snapshot"
down_revision = "0016_decision_feature_version"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "workspace_snapshots",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("session_id", sa.String(32), sa.ForeignKey("discover_sessions.id"),
                  nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("snapshot_version", sa.String(30), nullable=False),
        sa.Column("source_hash", sa.String(64), nullable=False),
        sa.Column("profile_version_id", sa.String(32), nullable=True),
        sa.Column("sections", sa.JSON(), nullable=False),
        sa.Column("section_status", sa.JSON(), nullable=False),
        sa.Column("build_meta", sa.JSON(), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("built_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_workspace_snapshots_session_id", "workspace_snapshots",
                    ["session_id"])
    op.create_index("ix_workspace_snapshots_status", "workspace_snapshots",
                    ["status"])
    op.create_index("ix_workspace_snapshots_source_hash", "workspace_snapshots",
                    ["source_hash"])
    # the page-open query: latest READY/STALE snapshot for a session
    op.create_index("ix_ws_snapshot_lookup", "workspace_snapshots",
                    ["session_id", "status"])


def downgrade() -> None:
    op.drop_index("ix_ws_snapshot_lookup", table_name="workspace_snapshots")
    op.drop_index("ix_workspace_snapshots_source_hash", table_name="workspace_snapshots")
    op.drop_index("ix_workspace_snapshots_status", table_name="workspace_snapshots")
    op.drop_index("ix_workspace_snapshots_session_id", table_name="workspace_snapshots")
    op.drop_table("workspace_snapshots")
