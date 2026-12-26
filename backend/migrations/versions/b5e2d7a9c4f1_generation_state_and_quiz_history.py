"""generation state and quiz question history

Revision ID: b5e2d7a9c4f1
Revises: a3d8f1c6e2b7
Create Date: 2026-12-25 10:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'b5e2d7a9c4f1'
down_revision = 'a3d8f1c6e2b7'
branch_labels = None
depends_on = None


def _has_table(name):
    return name in sa.inspect(op.get_bind()).get_table_names()


def _has_index(table, name):
    return name in {i['name'] for i in sa.inspect(op.get_bind()).get_indexes(table)}


def upgrade():
    # app.py runs db.create_all() on import, so the tables may already exist.
    if not _has_table('content_generation_states'):
        op.create_table(
            'content_generation_states',
            sa.Column('key', sa.String(length=200), nullable=False),
            sa.Column('status', sa.String(length=20), nullable=False),
            sa.Column('lease_owner', sa.String(length=64), nullable=True),
            sa.Column('lease_expires_at', sa.DateTime(), nullable=True),
            sa.Column('failure_count', sa.Integer(), nullable=False),
            sa.Column('next_attempt_at', sa.DateTime(), nullable=True),
            sa.Column('last_error', sa.String(length=200), nullable=True),
            sa.Column('last_success_at', sa.DateTime(), nullable=True),
            sa.Column('updated_at', sa.DateTime(), nullable=True),
            sa.PrimaryKeyConstraint('key'),
        )
    if not _has_table('quiz_question_history'):
        op.create_table(
            'quiz_question_history',
            sa.Column('id', sa.Integer(), nullable=False),
            sa.Column('student_id', sa.Integer(), nullable=False),
            sa.Column('question_id', sa.Integer(), nullable=False),
            sa.Column('answered_at', sa.DateTime(), nullable=True),
            sa.ForeignKeyConstraint(['student_id'], ['students.id']),
            sa.PrimaryKeyConstraint('id'),
            sa.UniqueConstraint('student_id', 'question_id', name='uq_quiz_history_student_question'),
        )
    if not _has_index('quiz_question_history', 'ix_quiz_question_history_student_id'):
        op.create_index('ix_quiz_question_history_student_id', 'quiz_question_history', ['student_id'], unique=False)


def downgrade():
    op.drop_table('quiz_question_history')
    op.drop_table('content_generation_states')
