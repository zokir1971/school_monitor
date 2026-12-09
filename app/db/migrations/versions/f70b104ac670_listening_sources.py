"""Teacher-confirmed text/audio pairs for listening tasks; retain all existing data."""
from alembic import op
import sqlalchemy as sa
revision='f70b104ac670'
down_revision='f69b104ac669'
branch_labels=None
depends_on=None


def upgrade():
    op.create_table('question_bank_listening_sources',
        sa.Column('id',sa.String(32),primary_key=True),
        sa.Column('user_id',sa.Integer(),sa.ForeignKey('users.id',ondelete='RESTRICT'),nullable=False),
        sa.Column('subject_id',sa.Integer(),sa.ForeignKey('subjects.id',ondelete='RESTRICT'),nullable=False),
        sa.Column('language',sa.String(2),nullable=False),
        sa.Column('text',sa.Text(),nullable=False),
        sa.Column('text_hash',sa.String(64),nullable=False),
        sa.Column('object_key',sa.String(255)),sa.Column('spoken_text',sa.Text()),
        sa.Column('state',sa.String(12),nullable=False),sa.Column('error_code',sa.String(40)),
        sa.Column('model',sa.String(80),nullable=False),sa.Column('voice',sa.String(40),nullable=False),
        sa.Column('created_at',sa.DateTime(timezone=True),server_default=sa.func.now(),nullable=False),
        sa.Column('confirmed_at',sa.DateTime(timezone=True)),
        sa.CheckConstraint("language IN ('kk','ru','en')",name='ck_listening_language'),
        sa.CheckConstraint("state IN ('running','ready','confirmed','failed')",name='ck_listening_state'))
    op.create_index('ix_listening_owner_created','question_bank_listening_sources',['user_id','created_at'])


def downgrade():
    raise RuntimeError('Retain confirmed audio sources and references in saved assessments.')
