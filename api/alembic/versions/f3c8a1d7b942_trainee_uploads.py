"""who uploaded a file of the Documents page

Only adds two columns. Until now only a chief could upload, so that is what the
existing files get; who it was is in the change log.

Revision ID: f3c8a1d7b942
Revises: d6b0f4a8e315
Create Date: 2026-12-31 20:00:00

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'f3c8a1d7b942'
down_revision = 'd6b0f4a8e315'
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == 'sqlite' and not bind.connection.dbapi_connection.in_transaction:
        # All or nothing; see 7c1e5a90d2f4.
        bind.exec_driver_sql('BEGIN IMMEDIATE')
    op.add_column('document_files', sa.Column(
        'uploader_role', sa.String(length=10), nullable=False, server_default='chief'))
    op.add_column('document_files', sa.Column('uploader_name', sa.Text(), nullable=True))


def downgrade() -> None:
    """Forgets who uploaded each file. The files stay."""
    op.drop_column('document_files', 'uploader_name')
    op.drop_column('document_files', 'uploader_role')
