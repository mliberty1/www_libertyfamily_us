"""invite-only groups

Revision ID: 159c0f4e2559
Revises: 589e0b632614
Create Date: 2026-12-31 17:25:59.568080

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '159c0f4e2559'
down_revision = '589e0b632614'
branch_labels = None
depends_on = None


def upgrade():
    # Plain ALTER TABLE, not batch mode: rebuilding groups with foreign keys
    # on would cascade to its memberships.
    op.add_column('groups', sa.Column('invite_only', sa.Boolean(), server_default='0',
                                      nullable=False))
    # Gift exchange sign-ups are by invitation.
    op.execute("UPDATE groups SET invite_only = 1 WHERE app = 'exchange'")


def downgrade():
    op.drop_column('groups', 'invite_only')
