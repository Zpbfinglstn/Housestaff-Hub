"""trainee groups, who may take a shift type, people needed per day

Only adds: three empty tables and one column on ``shift_types`` that is 1 for
every existing type. Without a row in the new tables every type stays open to
everybody, as before.

Revision ID: e2a7b93c5f18
Revises: c4d8f21b6e07
Create Date: 2026-12-29 23:00:00

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'e2a7b93c5f18'
down_revision = 'c4d8f21b6e07'
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == 'sqlite' and not bind.connection.dbapi_connection.in_transaction:
        # All or nothing; see 7c1e5a90d2f4.
        bind.exec_driver_sql('BEGIN IMMEDIATE')
    op.create_table('trainee_groups',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('name', sa.Text(), nullable=False),
    sa.Column('color', sa.String(length=7), nullable=True),
    sa.Column('levels', sa.Text(), nullable=False),
    sa.Column('created_at', sa.TIMESTAMP(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('name')
    )
    op.create_table('trainee_group_members',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('group_id', sa.String(length=36), nullable=False),
    sa.Column('fellow_id', sa.String(length=36), nullable=False),
    sa.Column('start_date', sa.Date(), nullable=True),
    sa.Column('end_date', sa.Date(), nullable=True),
    sa.ForeignKeyConstraint(['group_id'], ['trainee_groups.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['fellow_id'], ['fellows.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_trainee_group_members_group_id'), 'trainee_group_members', ['group_id'], unique=False)
    op.create_index(op.f('ix_trainee_group_members_fellow_id'), 'trainee_group_members', ['fellow_id'], unique=False)
    op.create_table('shift_type_rules',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('shift_type_id', sa.String(length=36), nullable=False),
    sa.Column('starts_on', sa.Date(), nullable=True),
    sa.Column('levels', sa.Text(), nullable=False),
    sa.Column('group_ids', sa.Text(), nullable=False),
    sa.ForeignKeyConstraint(['shift_type_id'], ['shift_types.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_shift_type_rules_shift_type_id'), 'shift_type_rules', ['shift_type_id'], unique=False)
    op.add_column('shift_types', sa.Column('people_needed', sa.Integer(), server_default=sa.text('1'), nullable=False))


def downgrade() -> None:
    """Removes what this revision added, and with it every group and rule."""
    op.drop_column('shift_types', 'people_needed')
    op.drop_table('shift_type_rules')
    op.drop_table('trainee_group_members')
    op.drop_table('trainee_groups')
