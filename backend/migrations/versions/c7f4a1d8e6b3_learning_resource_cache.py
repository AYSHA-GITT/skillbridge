"""learning resource cache and API usage

Revision ID: c7f4a1d8e6b3
Revises: b5e2d7a9c4f1
Create Date: 2026-12-25 12:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'c7f4a1d8e6b3'
down_revision = 'b5e2d7a9c4f1'
branch_labels = None
depends_on = None


def _has_table(name):
    return name in sa.inspect(op.get_bind()).get_table_names()


def _has_index(table, name):
    return name in {i['name'] for i in sa.inspect(op.get_bind()).get_indexes(table)}


def upgrade():
    # app.py runs db.create_all() on import, so the tables may already exist.
    if not _has_table('learning_resource_cache'):
        op.create_table(
            'learning_resource_cache',
            sa.Column('key', sa.String(length=80), nullable=False),
            sa.Column('provider', sa.String(length=20), nullable=False),
            sa.Column('skill_name', sa.String(length=100), nullable=True),
            sa.Column('search_text', sa.String(length=300), nullable=True),
            sa.Column('payload', sa.Text(), nullable=False),
            sa.Column('fetched_at', sa.DateTime(), nullable=False),
            sa.Column('expires_at', sa.DateTime(), nullable=False),
            sa.PrimaryKeyConstraint('key'),
        )
    if not _has_index('learning_resource_cache', 'ix_learning_resource_cache_expires_at'):
        op.create_index('ix_learning_resource_cache_expires_at', 'learning_resource_cache', ['expires_at'], unique=False)
    if not _has_table('api_usage'):
        op.create_table(
            'api_usage',
            sa.Column('provider', sa.String(length=20), nullable=False),
            sa.Column('day', sa.String(length=10), nullable=False),
            sa.Column('calls', sa.Integer(), nullable=False),
            sa.PrimaryKeyConstraint('provider', 'day'),
        )


def downgrade():
    op.drop_table('api_usage')
    op.drop_table('learning_resource_cache')
