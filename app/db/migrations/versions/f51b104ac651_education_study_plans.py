"""Versioned normative curricula and school working plans. No existing assignments are rewritten."""
from alembic import op
import sqlalchemy as sa

revision = 'f51b104ac651'
down_revision = 'f50b104ac650'
branch_labels = None
depends_on = None

def upgrade():

    op.create_table('education_curriculum_versions',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('code', sa.String(length=80), nullable=False),
    sa.Column('revision', sa.Integer(), nullable=False),
    sa.Column('title_ru', sa.String(length=255), nullable=False),
    sa.Column('title_kk', sa.String(length=255), nullable=False),
    sa.Column('legal_reference', sa.String(length=500), nullable=False),
    sa.Column('source_url', sa.String(length=1000), nullable=False),
    sa.Column('appendix', sa.String(length=120), nullable=False),
    sa.Column('school_kind', sa.String(length=120), nullable=False),
    sa.Column('language', sa.String(length=5), nullable=False),
    sa.Column('grade', sa.Integer(), nullable=False),
    sa.Column('track', sa.String(length=10), nullable=False),
    sa.Column('year_from', sa.Integer(), nullable=False),
    sa.Column('year_to', sa.Integer(), nullable=False),
    sa.Column('variable_weekly', sa.Numeric(precision=7, scale=2), nullable=False),
    sa.Column('variable_annual', sa.Numeric(precision=9, scale=2), nullable=False),
    sa.Column('total_weekly', sa.Numeric(precision=7, scale=2), nullable=False),
    sa.Column('total_annual', sa.Numeric(precision=9, scale=2), nullable=False),
    sa.Column('notes_ru', sa.Text(), nullable=False),
    sa.Column('notes_kk', sa.Text(), nullable=False),
    sa.Column('status', sa.String(length=12), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=False),
    sa.Column('published_by', sa.Integer(), nullable=True),
    sa.Column('published_at', sa.DateTime(timezone=True), nullable=True),
    sa.CheckConstraint("language IN ('kz','ru','uz','ug','tg') AND grade BETWEEN 1 AND 12", name='ck_edu_cv_context'),
    sa.CheckConstraint("status IN ('draft','published')", name='ck_edu_cv_status'),
    sa.CheckConstraint("track='' OR (grade IN (10,11) AND track IN ('emn','ogn'))", name='ck_edu_cv_track'),
    sa.CheckConstraint('revision>0 AND year_from BETWEEN 2000 AND 2100 AND year_to BETWEEN year_from AND 2100', name='ck_edu_cv_years'),
    sa.CheckConstraint('variable_weekly>=0 AND variable_annual>=0 AND total_weekly>=variable_weekly AND total_annual>=variable_annual', name='ck_edu_cv_budget'),
    sa.ForeignKeyConstraint(['created_by'], ['users.id'], ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['published_by'], ['users.id'], ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('code', 'revision', name='uq_edu_cv_revision')
    )
    op.create_table('education_curriculum_version_lines',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('version_id', sa.Integer(), nullable=False),
    sa.Column('subject_id', sa.Integer(), nullable=False),
    sa.Column('name_ru', sa.String(length=255), nullable=False),
    sa.Column('name_kk', sa.String(length=255), nullable=False),
    sa.Column('component', sa.String(length=12), nullable=False),
    sa.Column('weekly', sa.Numeric(precision=7, scale=2), nullable=False),
    sa.Column('annual', sa.Numeric(precision=9, scale=2), nullable=False),
    sa.Column('split_policy', sa.String(length=500), nullable=False),
    sa.CheckConstraint("component IN ('invariant','variable')", name='ck_edu_cvl_component'),
    sa.CheckConstraint('weekly>0 AND annual>0 AND weekly<=80 AND annual<=5000', name='ck_edu_cvl_hours'),
    sa.ForeignKeyConstraint(['subject_id'], ['subjects.id'], ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['version_id'], ['education_curriculum_versions.id'], ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('id', 'version_id', name='uq_edu_cvl_context'),
    sa.UniqueConstraint('version_id', 'subject_id', name='uq_edu_cvl_subject')
    )
    op.create_table('education_school_study_plans',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('school_id', sa.Integer(), nullable=False),
    sa.Column('class_id', sa.Integer(), nullable=False),
    sa.Column('version_id', sa.Integer(), nullable=False),
    sa.Column('revision', sa.Integer(), nullable=False),
    sa.Column('status', sa.String(length=12), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=False),
    sa.Column('approved_by', sa.Integer(), nullable=True),
    sa.Column('approved_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('school_kind_confirmed', sa.Boolean(), nullable=False),
    sa.CheckConstraint("status IN ('draft','approved','superseded') AND revision>0", name='ck_edu_sp_status'),
    sa.ForeignKeyConstraint(['approved_by'], ['users.id'], ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['class_id', 'school_id'], ['school_classes.id', 'school_classes.school_id'], ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['created_by'], ['users.id'], ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['school_id'], ['schools.id'], ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['version_id'], ['education_curriculum_versions.id'], ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('class_id', 'revision', name='uq_edu_sp_revision'),
    sa.UniqueConstraint('id', 'version_id', name='uq_edu_sp_version')
    )
    op.create_index('uq_edu_sp_current_draft', 'education_school_study_plans', ['class_id'], unique=True, postgresql_where=sa.text("status='draft'"), sqlite_where=sa.text("status='draft'"))
    op.create_index('uq_edu_sp_current_approved', 'education_school_study_plans', ['class_id'], unique=True, postgresql_where=sa.text("status='approved'"), sqlite_where=sa.text("status='approved'"))
    op.create_index(op.f('ix_education_school_study_plans_school_id'), 'education_school_study_plans', ['school_id'], unique=False)
    op.create_table('education_school_study_plan_lines',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('plan_id', sa.Integer(), nullable=False),
    sa.Column('version_id', sa.Integer(), nullable=False),
    sa.Column('version_line_id', sa.Integer(), nullable=False),
    sa.Column('weekly', sa.Numeric(precision=7, scale=2), nullable=False),
    sa.Column('annual', sa.Numeric(precision=9, scale=2), nullable=False),
    sa.CheckConstraint('weekly>=0 AND annual>=0 AND weekly<=80 AND annual<=5000', name='ck_edu_spl_hours'),
    sa.ForeignKeyConstraint(['plan_id', 'version_id'], ['education_school_study_plans.id', 'education_school_study_plans.version_id'], ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['version_line_id', 'version_id'], ['education_curriculum_version_lines.id', 'education_curriculum_version_lines.version_id'], ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('plan_id', 'version_line_id', name='uq_edu_spl_line')
    )
    op.create_index(op.f('ix_education_school_study_plan_lines_plan_id'), 'education_school_study_plan_lines', ['plan_id'], unique=False)


def downgrade():
    if op.get_context().as_sql:
        raise RuntimeError('A live database check is required before removing study-plan tables.')
    for name in ('education_school_study_plan_lines','education_school_study_plans','education_curriculum_version_lines','education_curriculum_versions'):
        if op.get_bind().scalar(sa.text('SELECT EXISTS (SELECT 1 FROM '+name+' LIMIT 1)')):
            raise RuntimeError('Study-plan data exists. Keep the schema and restore application sources only.')

    op.drop_index(op.f('ix_education_school_study_plan_lines_plan_id'), table_name='education_school_study_plan_lines')
    op.drop_table('education_school_study_plan_lines')
    op.drop_index('uq_edu_sp_current_draft', table_name='education_school_study_plans', postgresql_where=sa.text("status='draft'"), sqlite_where=sa.text("status='draft'"))
    op.drop_index('uq_edu_sp_current_approved', table_name='education_school_study_plans', postgresql_where=sa.text("status='approved'"), sqlite_where=sa.text("status='approved'"))
    op.drop_index(op.f('ix_education_school_study_plans_school_id'), table_name='education_school_study_plans')
    op.drop_table('education_school_study_plans')
    op.drop_table('education_curriculum_version_lines')
    op.drop_table('education_curriculum_versions')

