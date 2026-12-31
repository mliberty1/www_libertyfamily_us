"""users may share an email address

Revision ID: 0b229f0a7bdc
Revises: 366bc2ee43bd
Create Date: 2026-12-31 16:28:03.574485

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '0b229f0a7bdc'
down_revision = '366bc2ee43bd'
branch_labels = None
depends_on = None


def _rebuild_users(change):
    """Rebuild the users table without disturbing the rows that refer to it.

    SQLite cannot drop a unique constraint in place, so Alembic copies the
    table and drops the original. With foreign keys on, that drop would
    cascade to login links and memberships, so they are switched off for the
    rebuild and checked afterwards. The pragma is ignored inside a
    transaction; refuse to continue unless it took effect.
    """
    bind = op.get_bind()
    bind.exec_driver_sql('PRAGMA foreign_keys=OFF')
    if bind.exec_driver_sql('PRAGMA foreign_keys').scalar() != 0:
        raise RuntimeError('could not switch foreign keys off; users table left unchanged')
    # Views that read users must not block the rename back to that name.
    bind.exec_driver_sql('PRAGMA legacy_alter_table=ON')
    try:
        with op.batch_alter_table('users', schema=None) as batch_op:
            change(batch_op)
        broken = bind.exec_driver_sql('PRAGMA foreign_key_check').fetchall()
        if broken:
            raise RuntimeError(f'foreign key check failed after rebuild: {broken[:5]}')
        # The copy opened a transaction, and the pragmas below need it closed.
        if bind.connection.dbapi_connection.in_transaction:
            bind.exec_driver_sql('COMMIT')
    finally:
        bind.exec_driver_sql('PRAGMA legacy_alter_table=OFF')
        bind.exec_driver_sql('PRAGMA foreign_keys=ON')


def upgrade():
    def change(batch_op):
        batch_op.drop_constraint(batch_op.f('uq_users_email'), type_='unique')
        batch_op.create_index(batch_op.f('ix_users_email'), ['email'], unique=False)
    _rebuild_users(change)


def downgrade():
    def change(batch_op):
        batch_op.drop_index(batch_op.f('ix_users_email'))
        batch_op.create_unique_constraint(batch_op.f('uq_users_email'), ['email'])
    _rebuild_users(change)
