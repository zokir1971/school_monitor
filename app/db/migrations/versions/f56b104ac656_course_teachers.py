"""Course teacher history and stable course lineage across working-plan revisions."""
from alembic import op
import sqlalchemy as sa
revision='f56b104ac656'
down_revision='f55b104ac655'
branch_labels=None
depends_on=None

def upgrade():
    with op.batch_alter_table('education_school_study_plan_courses')as b:
        b.add_column(sa.Column('origin_course_id',sa.Integer(),nullable=True))
        b.create_foreign_key('fk_school_course_origin','education_school_study_plan_courses',['origin_course_id'],['id'],ondelete='RESTRICT')
    op.create_table('education_school_course_teachers',
        sa.Column('id',sa.Integer(),primary_key=True),
        sa.Column('course_id',sa.Integer(),sa.ForeignKey('education_school_study_plan_courses.id',ondelete='RESTRICT'),nullable=False),
        sa.Column('school_id',sa.Integer(),nullable=False),sa.Column('school_class_id',sa.Integer(),nullable=False),
        sa.Column('staff_member_id',sa.Integer(),sa.ForeignKey('school_staff_members.id',ondelete='RESTRICT'),nullable=False),
        sa.Column('teacher_name_snapshot',sa.String(255),nullable=False),sa.Column('is_active',sa.Boolean(),nullable=False),
        sa.Column('assigned_at',sa.DateTime(timezone=True),nullable=False),sa.Column('unassigned_at',sa.DateTime(timezone=True),nullable=True),
        sa.ForeignKeyConstraint(['school_class_id','school_id'],['school_classes.id','school_classes.school_id'],ondelete='RESTRICT'),
        sa.CheckConstraint('unassigned_at IS NULL OR unassigned_at >= assigned_at',name='ck_school_course_teacher_dates'))
    op.create_index('uq_school_course_teacher_active','education_school_course_teachers',['course_id'],unique=True,postgresql_where=sa.text('is_active'),sqlite_where=sa.text('is_active'))
    op.create_index('ix_school_course_teacher_school_class','education_school_course_teachers',['school_id','school_class_id','is_active'])

def downgrade():
    if op.get_context().as_sql:raise RuntimeError('Run downgrade online to check course assignments.')
    db=op.get_bind()
    if db.execute(sa.text('SELECT 1 FROM education_school_course_teachers LIMIT 1')).first()or db.execute(sa.text('SELECT 1 FROM education_school_study_plan_courses WHERE origin_course_id IS NOT NULL LIMIT 1')).first():
        raise RuntimeError('Course teacher history or revision links exist. Export and reconcile them before downgrade.')
    op.drop_index('ix_school_course_teacher_school_class',table_name='education_school_course_teachers')
    op.drop_index('uq_school_course_teacher_active',table_name='education_school_course_teachers')
    op.drop_table('education_school_course_teachers')
    with op.batch_alter_table('education_school_study_plan_courses')as b:
        b.drop_constraint('fk_school_course_origin',type_='foreignkey');b.drop_column('origin_course_id')
