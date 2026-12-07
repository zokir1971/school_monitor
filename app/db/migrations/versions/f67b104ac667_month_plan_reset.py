"""Audited reset of one monthly plan; annual plans remain unchanged."""
from alembic import op
import sqlalchemy as sa
revision='f67b104ac667'
down_revision='f66b104ac666'
branch_labels=None
depends_on=None

def upgrade():
    op.drop_constraint('ck_planning_data_op_kind','planning_data_operations',type_='check')
    op.create_check_constraint('ck_planning_data_op_kind','planning_data_operations',"kind IN ('school_reset','archive_delete','month_reset')")
    for name in ('month_plan_id','calendar_year','month'):
        op.add_column('planning_data_operations',sa.Column(name,sa.Integer(),nullable=True))
    op.create_check_constraint('ck_planning_data_month_scope','planning_data_operations',
        "(kind='month_reset' AND month_plan_id IS NOT NULL AND calendar_year IS NOT NULL AND month IS NOT NULL AND month BETWEEN 1 AND 12 AND month<>7) OR (kind<>'month_reset' AND month_plan_id IS NULL AND calendar_year IS NULL AND month IS NULL)")
    op.add_column('planning_data_operation_items',sa.Column('replacement_month_plan_id',sa.Integer(),nullable=True))

def downgrade():
    raise RuntimeError('Deletion audit must be retained. Roll back application sources without dropping this migration.')
