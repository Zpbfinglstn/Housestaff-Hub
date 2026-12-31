"""own logins, computed training levels, names in the change log

Only adds: one table, one column on ``fellows``, two on ``audit_log``. Levels
entered so far are taken to be right on the day of the upgrade; from then on
they go up every year.

Revision ID: c4d8f21b6e07
Revises: 7c1e5a90d2f4
Create Date: 2026-12-29 20:00:00

"""
from datetime import datetime

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'c4d8f21b6e07'
down_revision = '7c1e5a90d2f4'
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == 'sqlite' and not bind.connection.dbapi_connection.in_transaction:
        # All or nothing; see 7c1e5a90d2f4.
        bind.exec_driver_sql('BEGIN IMMEDIATE')
    op.create_table('accounts',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('fellow_id', sa.String(length=36), nullable=False),
    sa.Column('role', sa.String(length=20), nullable=False),
    sa.Column('active', sa.Boolean(), nullable=False),
    sa.Column('password_hash', sa.Text(), nullable=True),
    sa.Column('token_version', sa.Integer(), nullable=False),
    sa.Column('invite_hash', sa.String(length=64), nullable=True),
    sa.Column('invite_expires_at', sa.TIMESTAMP(timezone=True), nullable=True),
    sa.Column('created_at', sa.TIMESTAMP(timezone=True), nullable=False),
    sa.CheckConstraint("role IN ('chief', 'fellow')", name='check_account_role'),
    sa.ForeignKeyConstraint(['fellow_id'], ['fellows.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('fellow_id'),
    sa.UniqueConstraint('invite_hash')
    )
    op.add_column('fellows', sa.Column('training_year_as_of', sa.Date(), nullable=True))
    op.add_column('audit_log', sa.Column('actor_id', sa.String(length=36), nullable=True))
    op.add_column('audit_log', sa.Column('actor_name', sa.Text(), nullable=True))
    fellows = sa.table('fellows', sa.column('training_year', sa.Integer()),
                       sa.column('training_year_as_of', sa.Date()))
    bind.execute(fellows.update().where(fellows.c.training_year.is_not(None))
                 .values(training_year_as_of=datetime.utcnow().date()))


def downgrade() -> None:
    """Removes what this revision added, and with it every own login."""
    op.drop_column('audit_log', 'actor_name')
    op.drop_column('audit_log', 'actor_id')
    op.drop_column('fellows', 'training_year_as_of')
    op.drop_table('accounts')
