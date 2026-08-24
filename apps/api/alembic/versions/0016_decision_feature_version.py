"""policy decisions log their feature/context contract version

Revision ID: 0016_decision_feature_version
Revises: 0015_registry_artifact
"""
from alembic import op
import sqlalchemy as sa

revision = "0016_decision_feature_version"
down_revision = "0015_registry_artifact"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("policy_decisions",
                  sa.Column("feature_version", sa.String(40), nullable=True))


def downgrade() -> None:
    op.drop_column("policy_decisions", "feature_version")
