"""discovery feedback: explicit judgments on the Edge and on opportunities

Revision ID: 0014_edge_feedback
Revises: 0013_embedding_cache
"""
from alembic import op
import sqlalchemy as sa

revision = "0014_edge_feedback"
down_revision = "0013_embedding_cache"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "discovery_feedback",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("session_id", sa.String(32), sa.ForeignKey("discover_sessions.id"),
                  nullable=False),
        sa.Column("subject_kind", sa.String(30), nullable=False),
        sa.Column("subject_key", sa.String(200), nullable=False),
        sa.Column("answer", sa.String(20), nullable=False),
        sa.Column("note", sa.String(500), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_discovery_feedback_session_id", "discovery_feedback",
                    ["session_id"])


def downgrade() -> None:
    op.drop_index("ix_discovery_feedback_session_id", table_name="discovery_feedback")
    op.drop_table("discovery_feedback")
