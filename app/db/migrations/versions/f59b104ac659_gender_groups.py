"""Explicit student sex and gender grouping; no inference or automatic data changes."""
from alembic import op
import sqlalchemy as sa
revision='f59b104ac659'
down_revision='f58b104ac658'
branch_labels=None
depends_on=None

def upgrade():
    op.add_column('school_students',sa.Column('sex',sa.String(6),nullable=True))
    op.create_check_constraint('ck_school_student_sex','school_students',"sex IS NULL OR sex IN ('male','female')")
    op.drop_constraint('ck_subject_grouping_mode','education_subject_grouping_policies',type_='check')
    op.create_check_constraint('ck_subject_grouping_mode','education_subject_grouping_policies',"mode IN ('whole','locality','fixed','always','manual','capacity','gender')")
    op.drop_constraint('ck_offer_grouping_fields','school_class_subjects',type_='check')
    op.create_check_constraint('ck_offer_grouping_fields','school_class_subjects',"group_count BETWEEN 1 AND 10 AND manual_group_limit BETWEEN 2 AND 10 AND manual_group_min BETWEEN 1 AND manual_group_limit AND (manual_group_count IS NULL OR manual_group_count BETWEEN 1 AND 10) AND partition_mode IN ('auto','manual','gender') AND partition_revision>=0")

def downgrade():
    if op.get_context().as_sql:raise RuntimeError('Run downgrade online for gender data checks.')
    db=op.get_bind()
    for q in ["SELECT 1 FROM school_students WHERE sex IS NOT NULL LIMIT 1","SELECT 1 FROM education_subject_grouping_policies WHERE mode='gender' LIMIT 1","SELECT 1 FROM school_class_subjects WHERE partition_mode='gender' LIMIT 1"]:
        if db.execute(sa.text(q)).first():raise RuntimeError('Student sex or gender grouping history exists. Reconcile/export before downgrade.')
    op.drop_constraint('ck_offer_grouping_fields','school_class_subjects',type_='check')
    op.create_check_constraint('ck_offer_grouping_fields','school_class_subjects',"group_count BETWEEN 1 AND 10 AND manual_group_limit BETWEEN 2 AND 10 AND manual_group_min BETWEEN 1 AND manual_group_limit AND (manual_group_count IS NULL OR manual_group_count BETWEEN 1 AND 10) AND partition_mode IN ('auto','manual') AND partition_revision>=0")
    op.drop_constraint('ck_subject_grouping_mode','education_subject_grouping_policies',type_='check')
    op.create_check_constraint('ck_subject_grouping_mode','education_subject_grouping_policies',"mode IN ('whole','locality','fixed','always','manual','capacity')")
    op.drop_constraint('ck_school_student_sex','school_students',type_='check');op.drop_column('school_students','sex')
