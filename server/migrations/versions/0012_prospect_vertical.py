"""prospecção por vertical (Fintech, Agro, Retail)

Revision ID: 0012
Revises: 0011
"""
from alembic import op
import sqlalchemy as sa

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("prospect_lead", sa.Column("vertical", sa.String(20), nullable=False, server_default="fintech"))
    op.create_index("ix_prospect_ws_vertical", "prospect_lead", ["workspace_id", "vertical"])


def downgrade() -> None:
    op.drop_index("ix_prospect_ws_vertical", "prospect_lead")
    op.drop_column("prospect_lead", "vertical")
