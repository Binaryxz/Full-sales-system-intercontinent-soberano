"""screening dos canais (WhatsApp, Chatwoot, anúncios, e-mail, agenda, CRM)

Revision ID: 0011
Revises: 0010
"""
from alembic import op
import sqlalchemy as sa

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "screening_canal",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("workspace_id", sa.UUID(), sa.ForeignKey("workspace.id", ondelete="CASCADE"), nullable=False),
        sa.Column("canal", sa.String(40), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("resumo", sa.Text(), nullable=False, server_default=""),
        sa.Column("dados", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("coletado_em", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("workspace_id", "canal", name="uq_screening_ws_canal"),
    )


def downgrade() -> None:
    op.drop_table("screening_canal")
