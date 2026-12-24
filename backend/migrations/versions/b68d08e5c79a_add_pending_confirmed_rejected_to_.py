"""add pending confirmed rejected to reviewstatus enum

Revision ID: b68d08e5c79a
Revises: 8e5c4bba343e
Create Date: 2026-03-05 15:51:04.680097

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b68d08e5c79a'
down_revision: Union[str, Sequence[str], None] = '8e5c4bba343e'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.execute("ALTER TYPE reviewstatus ADD VALUE IF NOT EXISTS 'PENDING'")
    op.execute("ALTER TYPE reviewstatus ADD VALUE IF NOT EXISTS 'CONFIRMED'")
    op.execute("ALTER TYPE reviewstatus ADD VALUE IF NOT EXISTS 'REJECTED'")


def downgrade() -> None:
    """Downgrade schema."""
    pass
