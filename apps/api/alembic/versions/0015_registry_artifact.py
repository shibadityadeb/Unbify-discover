"""model registry carries the artifact itself — production loads from Postgres

Revision ID: 0015_registry_artifact
Revises: 0014_edge_feedback
"""
from alembic import op
import sqlalchemy as sa

revision = "0015_registry_artifact"
down_revision = "0014_edge_feedback"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("model_registry", sa.Column("artifact", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("model_registry", "artifact")
