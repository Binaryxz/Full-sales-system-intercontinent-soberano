"""prospecção: histórico de contato (já chamamos? em qual canal) e dados do Apollo por lead

Revision ID: 0013
Revises: 0012
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("prospect_lead", sa.Column("historico", sa.JSON().with_variant(postgresql.JSONB(), "postgresql"),
                                             nullable=False, server_default="{}"))
    op.add_column("prospect_lead", sa.Column("historico_em", sa.DateTime(timezone=True)))


def downgrade() -> None:
    op.drop_column("prospect_lead", "historico_em")
    op.drop_column("prospect_lead", "historico")
