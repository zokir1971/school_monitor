"""Keep school course titles on working-plan lines, preserving normative subjects."""
from alembic import op
import sqlalchemy as sa
revision='f54b104ac654'
down_revision='f53b104ac653'
branch_labels=None
depends_on=None

def upgrade():
    op.add_column('education_school_study_plan_lines',sa.Column('course_name',sa.String(255),nullable=True))

def downgrade():
    bind=op.get_bind()
    if op.get_context().as_sql:
        # A destructive downgrade must check actual data before running.
        raise RuntimeError('Run downgrade online; stored school course names must be checked first.')
    if bind.execute(sa.text("SELECT 1 FROM education_school_study_plan_lines WHERE course_name IS NOT NULL AND trim(course_name)<>'' LIMIT 1")).first():
        raise RuntimeError('School course names exist; export and explicitly clear them before dropping the column.')
    op.drop_column('education_school_study_plan_lines','course_name')
