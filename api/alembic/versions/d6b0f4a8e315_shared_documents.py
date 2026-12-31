"""folders and files of the Documents page

Only adds: two empty tables. The upload limits need none: they are rows in
``app_settings``, and the environment variables apply until there are any.

Revision ID: d6b0f4a8e315
Revises: a9f3d6c21e74
Create Date: 2026-12-31 15:00:00

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'd6b0f4a8e315'
down_revision = 'a9f3d6c21e74'
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == 'sqlite' and not bind.connection.dbapi_connection.in_transaction:
        # All or nothing; see 7c1e5a90d2f4.
        bind.exec_driver_sql('BEGIN IMMEDIATE')
    op.create_table('document_folders',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('name', sa.Text(), nullable=False),
    sa.Column('parent_id', sa.String(length=36), nullable=True),
    sa.Column('created_at', sa.TIMESTAMP(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['parent_id'], ['document_folders.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_document_folders_parent_id'), 'document_folders', ['parent_id'], unique=False)
    op.create_table('document_files',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('folder_id', sa.String(length=36), nullable=True),
    sa.Column('name', sa.Text(), nullable=False),
    sa.Column('stored_name', sa.String(length=32), nullable=False),
    sa.Column('size_bytes', sa.Integer(), nullable=False),
    sa.Column('is_pdf', sa.Boolean(), nullable=False),
    sa.Column('status', sa.String(length=10), nullable=False),
    sa.Column('check_status', sa.String(length=10), nullable=False),
    sa.Column('check_detail', sa.Text(), nullable=False),
    sa.Column('created_at', sa.TIMESTAMP(timezone=True), nullable=False),
    sa.CheckConstraint("status IN ('held', 'ready')", name='check_document_file_status'),
    sa.CheckConstraint("check_status IN ('clear', 'partial', 'unchecked', 'flagged')", name='check_document_file_check'),
    sa.ForeignKeyConstraint(['folder_id'], ['document_folders.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('stored_name')
    )
    op.create_index(op.f('ix_document_files_folder_id'), 'document_files', ['folder_id'], unique=False)


def downgrade() -> None:
    """Removes every folder and file record. The stored files stay on the disk."""
    op.drop_index(op.f('ix_document_files_folder_id'), table_name='document_files')
    op.drop_table('document_files')
    op.drop_index(op.f('ix_document_folders_parent_id'), table_name='document_folders')
    op.drop_table('document_folders')
