"""ia geral

Revision ID: 0008
Revises: 0007
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

J = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")


def upgrade() -> None:
    op.create_table(
        "ia_geral_conversa",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("workspace_id", sa.UUID(), sa.ForeignKey("workspace.id", ondelete="RESTRICT"), nullable=False, index=True),
        sa.Column("usuario", sa.String(254), nullable=False),
        sa.Column("titulo", sa.String(160), nullable=False, server_default=""),
        sa.Column("mensagens", J, nullable=False),
        sa.Column("acoes", J, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_ia_geral_ws_user", "ia_geral_conversa", ["workspace_id", "usuario", "updated_at"])


def downgrade() -> None:
    op.drop_table("ia_geral_conversa")
