"""embedding cache: one vector per (model, text), shared across sessions

Revision ID: 0013_embedding_cache
Revises: 0012_profile_growth
"""
from alembic import op
import sqlalchemy as sa

revision = "0013_embedding_cache"
down_revision = "0012_profile_growth"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "embedding_cache",
        sa.Column("text_hash", sa.String(64), primary_key=True),
        sa.Column("model", sa.String(80), nullable=False),
        sa.Column("text", sa.String(300), nullable=False),
        sa.Column("vector", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_embedding_cache_model", "embedding_cache", ["model"])


def downgrade() -> None:
    op.drop_index("ix_embedding_cache_model", table_name="embedding_cache")
    op.drop_table("embedding_cache")
