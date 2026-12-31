"""exchange-only people

Revision ID: 3a7c9e5d1b20
Revises: 159c0f4e2559
Create Date: 2026-12-31 23:30:00

"""
from alembic import op
import sqlalchemy as sa

revision = '3a7c9e5d1b20'
down_revision = '159c0f4e2559'
branch_labels = None
depends_on = None


def upgrade():
    # Plain ALTER TABLE, not batch mode: rebuilding users with foreign keys
    # on would cascade to login links and memberships.
    op.add_column('users', sa.Column('exchange_only', sa.Boolean(), server_default='0',
                                     nullable=False))


def downgrade():
    op.drop_column('users', 'exchange_only')
