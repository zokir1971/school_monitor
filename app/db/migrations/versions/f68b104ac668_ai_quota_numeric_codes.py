"""Monthly generation quotas and versioned numeric pupil codes; existing data retained."""
from alembic import op
import sqlalchemy as sa
revision='f68b104ac668'
down_revision='f67b104ac667'
branch_labels=None
depends_on=None


def upgrade():
    op.create_table('user_ai_monthly_limits',
        sa.Column('user_id',sa.Integer(),sa.ForeignKey('users.id',ondelete='RESTRICT'),primary_key=True),
        sa.Column('monthly_limit',sa.Integer(),nullable=False),
        sa.Column('changed_by',sa.Integer(),sa.ForeignKey('users.id',ondelete='SET NULL')),
        sa.Column('updated_at',sa.DateTime(timezone=True),server_default=sa.func.now(),nullable=False),
        sa.CheckConstraint('monthly_limit BETWEEN 0 AND 1000',name='ck_user_ai_limit'))
    op.create_table('ai_generation_usage',
        sa.Column('operation_key',sa.String(80),primary_key=True),
        sa.Column('user_id',sa.Integer(),sa.ForeignKey('users.id',ondelete='RESTRICT'),nullable=False),
        sa.Column('period_start',sa.Date(),nullable=False),sa.Column('state',sa.String(12),nullable=False),
        sa.Column('lease_until',sa.DateTime(timezone=True),nullable=False),
        sa.Column('created_at',sa.DateTime(timezone=True),server_default=sa.func.now(),nullable=False),
        sa.Column('updated_at',sa.DateTime(timezone=True),server_default=sa.func.now(),nullable=False),
        sa.CheckConstraint("state IN ('reserved','used','released')",name='ck_ai_usage_state'))
    op.create_index('ix_ai_usage_user_month','ai_generation_usage',['user_id','period_start','state'])
    op.add_column('diagnostic_participants',sa.Column('access_code_counter',sa.Integer(),nullable=True))
    op.create_check_constraint('ck_diagnostic_code_counter','diagnostic_participants','access_code_counter IS NULL OR access_code_counter>=0')


def downgrade():
    raise RuntimeError('Retain generation usage and issued code metadata. Roll back application sources without dropping data.')
