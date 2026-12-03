"""School-year foreign-language choices with retained configuration history."""
from alembic import op
import sqlalchemy as sa
revision='f57b104ac657'
down_revision='f56b104ac656'
branch_labels=None
depends_on=None

def upgrade():
    op.create_table('education_school_foreign_languages',
        sa.Column('id',sa.Integer(),primary_key=True),
        sa.Column('school_id',sa.Integer(),sa.ForeignKey('schools.id',ondelete='RESTRICT'),nullable=False),
        sa.Column('academic_year_start',sa.Integer(),nullable=False),sa.Column('revision',sa.Integer(),nullable=False),
        sa.Column('primary_subject_id',sa.Integer(),sa.ForeignKey('subjects.id',ondelete='RESTRICT'),nullable=False),
        sa.Column('secondary_subject_id',sa.Integer(),sa.ForeignKey('subjects.id',ondelete='RESTRICT'),nullable=True),
        sa.Column('is_active',sa.Boolean(),nullable=False),sa.Column('changed_by',sa.Integer(),sa.ForeignKey('users.id',ondelete='RESTRICT'),nullable=False),
        sa.Column('changed_at',sa.DateTime(timezone=True),nullable=False),
        sa.CheckConstraint('academic_year_start BETWEEN 2000 AND 2100 AND revision>0',name='ck_school_foreign_year_revision'),
        sa.CheckConstraint('secondary_subject_id IS NULL OR secondary_subject_id<>primary_subject_id',name='ck_school_foreign_distinct'),
        sa.UniqueConstraint('school_id','academic_year_start','revision',name='uq_school_foreign_revision'))
    op.create_index('uq_school_foreign_current','education_school_foreign_languages',['school_id','academic_year_start'],unique=True,postgresql_where=sa.text('is_active'),sqlite_where=sa.text('is_active'))

def downgrade():
    if op.get_context().as_sql:raise RuntimeError('Run downgrade online to check foreign-language settings.')
    if op.get_bind().execute(sa.text('SELECT 1 FROM education_school_foreign_languages LIMIT 1')).first():raise RuntimeError('Foreign-language selection history exists; export and reconcile it before downgrade.')
    op.drop_index('uq_school_foreign_current',table_name='education_school_foreign_languages')
    op.drop_table('education_school_foreign_languages')
