"""Audited school VSHK resets and completed-year archive deletion."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
revision='f66b104ac666'
down_revision='f65b104ac665'
branch_labels=None
depends_on=None

def upgrade():
    op.create_table('planning_data_operations',
        sa.Column('id',sa.String(32),primary_key=True),
        sa.Column('actor_user_id',sa.Integer(),sa.ForeignKey('users.id',ondelete='RESTRICT'),nullable=False),
        sa.Column('kind',sa.String(20),nullable=False),sa.Column('state',sa.String(20),nullable=False),
        sa.Column('academic_year',sa.String(9),nullable=False),
        sa.Column('school_id',sa.Integer(),sa.ForeignKey('schools.id',ondelete='RESTRICT')),
        sa.Column('created_at',sa.DateTime(timezone=True),nullable=False),
        sa.Column('confirmed_at',sa.DateTime(timezone=True)),
        sa.Column('updated_at',sa.DateTime(timezone=True),nullable=False),
        sa.Column('error_code',sa.String(40)),
        sa.CheckConstraint("kind IN ('school_reset','archive_delete')",name='ck_planning_data_op_kind'),
        sa.CheckConstraint("state IN ('preparing','ready','queued','running','completed','partial','failed','expired')",name='ck_planning_data_op_state'))
    op.create_index('ix_planning_data_op_actor','planning_data_operations',['actor_user_id','created_at'])
    op.create_index('ix_planning_data_op_state','planning_data_operations',['state','created_at'])
    op.create_table('planning_data_operation_items',
        sa.Column('id',sa.Integer(),primary_key=True),
        sa.Column('operation_id',sa.String(32),sa.ForeignKey('planning_data_operations.id',ondelete='RESTRICT'),nullable=False),
        sa.Column('plan_id',sa.Integer(),nullable=False),
        sa.Column('school_id',sa.Integer(),sa.ForeignKey('schools.id',ondelete='RESTRICT'),nullable=False),
        sa.Column('school_name',sa.Text(),nullable=False),sa.Column('academic_year',sa.String(9),nullable=False),
        sa.Column('state',sa.String(20),nullable=False),sa.Column('fingerprint',sa.String(64)),
        sa.Column('summary',postgresql.JSONB(),nullable=False),sa.Column('backup_path',sa.Text()),
        sa.Column('backup_expires_at',sa.DateTime(timezone=True)),sa.Column('backup_purged_at',sa.DateTime(timezone=True)),
        sa.Column('error_code',sa.String(40)),sa.Column('updated_at',sa.DateTime(timezone=True),nullable=False),
        sa.CheckConstraint("state IN ('preparing','ready','running','cleanup_pending','done','failed')",name='ck_planning_data_item_state'))
    op.create_index('ix_planning_data_item_operation','planning_data_operation_items',['operation_id','id'])

def downgrade():
    raise RuntimeError('Deletion audit must be retained. Roll back application sources without dropping this migration.')
