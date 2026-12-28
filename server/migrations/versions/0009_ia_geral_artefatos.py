"""ia geral: artefatos (gráficos, aprovações) e anexos

Revision ID: 0009
Revises: 0008
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

J = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")


def upgrade() -> None:
    op.add_column("ia_geral_conversa", sa.Column("artefatos", J, nullable=False, server_default="[]"))
    op.add_column("ia_geral_conversa", sa.Column("anexos", J, nullable=False, server_default="[]"))


def downgrade() -> None:
    op.drop_column("ia_geral_conversa", "anexos")
    op.drop_column("ia_geral_conversa", "artefatos")
