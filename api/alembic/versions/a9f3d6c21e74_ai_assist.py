"""AI provider settings and article summaries

Only adds: two empty tables. Without a row in ``ai_settings`` the environment
variables apply, as before.

Revision ID: a9f3d6c21e74
Revises: e2a7b93c5f18
Create Date: 2026-12-31 09:00:00

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'a9f3d6c21e74'
down_revision = 'e2a7b93c5f18'
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == 'sqlite' and not bind.connection.dbapi_connection.in_transaction:
        # All or nothing; see 7c1e5a90d2f4.
        bind.exec_driver_sql('BEGIN IMMEDIATE')
    op.create_table('ai_settings',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('enabled', sa.Boolean(), nullable=False),
    sa.Column('provider', sa.String(length=20), nullable=False),
    sa.Column('base_url', sa.Text(), nullable=False),
    sa.Column('model', sa.Text(), nullable=False),
    sa.Column('timeout_seconds', sa.Integer(), nullable=False),
    sa.Column('max_output_tokens', sa.Integer(), nullable=False),
    sa.Column('temperature', sa.Float(), nullable=True),
    sa.Column('max_article_chars', sa.Integer(), nullable=False),
    sa.Column('extra_instructions', sa.Text(), nullable=False),
    sa.CheckConstraint('id = 1', name='check_ai_settings_single_row'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_table('article_summaries',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('article_id', sa.String(length=36), nullable=False),
    sa.Column('kind', sa.String(length=10), nullable=False),
    sa.Column('text', sa.Text(), nullable=False),
    sa.Column('provider', sa.Text(), nullable=False),
    sa.Column('model', sa.Text(), nullable=False),
    sa.Column('input_cut', sa.Boolean(), nullable=False),
    sa.Column('output_cut', sa.Boolean(), nullable=False),
    sa.Column('source', sa.String(length=64), nullable=False),
    sa.Column('created_at', sa.TIMESTAMP(timezone=True), nullable=False),
    sa.CheckConstraint("kind IN ('abstract', 'article')", name='check_article_summary_kind'),
    sa.ForeignKeyConstraint(['article_id'], ['articles.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('article_id', 'kind', name='uq_article_summary')
    )


def downgrade() -> None:
    """Removes the provider settings and every summary."""
    op.drop_table('article_summaries')
    op.drop_table('ai_settings')
