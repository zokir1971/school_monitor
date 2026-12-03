"""Several courses per school working-plan allocation, retaining existing titles and hours."""
from alembic import op
import sqlalchemy as sa
revision='f55b104ac655'
down_revision='f54b104ac654'
branch_labels=None
depends_on=None

def upgrade():
    op.create_table('education_school_study_plan_courses',
        sa.Column('id',sa.Integer(),primary_key=True),
        sa.Column('plan_line_id',sa.Integer(),sa.ForeignKey('education_school_study_plan_lines.id',ondelete='RESTRICT'),nullable=False),
        sa.Column('name',sa.String(255),nullable=False),
        sa.Column('weekly',sa.Numeric(7,2),nullable=False),
        sa.Column('annual',sa.Numeric(9,2),nullable=False),
        sa.CheckConstraint('weekly>=0 AND annual>=0 AND weekly<=80 AND annual<=5000',name='ck_edu_course_hours'))
    op.create_index('ix_education_school_study_plan_courses_plan_line_id','education_school_study_plan_courses',['plan_line_id'])
    op.execute(sa.text("""INSERT INTO education_school_study_plan_courses (plan_line_id,name,weekly,annual)
SELECT a.id,a.course_name,a.weekly,a.annual FROM education_school_study_plan_lines a
JOIN education_curriculum_version_lines n ON n.id=a.version_line_id AND n.version_id=a.version_id
WHERE n.component='variable' AND a.course_name IS NOT NULL AND trim(a.course_name)<>''"""))

def downgrade():
    if op.get_context().as_sql:raise RuntimeError('Run downgrade online to check stored school courses.')
    if op.get_bind().execute(sa.text('SELECT 1 FROM education_school_study_plan_courses LIMIT 1')).first():raise RuntimeError('School courses exist; export them before dropping the table.')
    op.drop_index('ix_education_school_study_plan_courses_plan_line_id',table_name='education_school_study_plan_courses')
    op.drop_table('education_school_study_plan_courses')
