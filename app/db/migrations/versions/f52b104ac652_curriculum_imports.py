"""Persist owner-bound review of bulk normative packages; do not modify existing curricula."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
revision='f52b104ac652'
down_revision='f51b104ac651'
branch_labels=None
depends_on=None

def upgrade():
    with op.batch_alter_table('education_curriculum_version_lines')as batch:
        batch.drop_constraint('uq_edu_cvl_subject',type_='unique')
        batch.create_unique_constraint('uq_edu_cvl_subject_component',['version_id','subject_id','component'])
    op.create_table('education_curriculum_imports',
        sa.Column('id',sa.Integer(),primary_key=True),sa.Column('owner_id',sa.Integer(),sa.ForeignKey('users.id',ondelete='RESTRICT'),nullable=False),
        sa.Column('filename',sa.String(255),nullable=False),sa.Column('source_sha256',sa.String(64),nullable=False),
        sa.Column('payload',postgresql.JSONB().with_variant(sa.JSON(),'sqlite'),nullable=False),sa.Column('mapping',postgresql.JSONB().with_variant(sa.JSON(),'sqlite'),nullable=False),
        sa.Column('checked_revision',sa.String(64)),sa.Column('status',sa.String(12),nullable=False),
        sa.Column('result',postgresql.JSONB().with_variant(sa.JSON(),'sqlite'),nullable=False),sa.Column('created_at',sa.DateTime(timezone=True),server_default=sa.func.now(),nullable=False),
        sa.CheckConstraint("status IN ('preview','applied')",name='ck_edu_import_status'))
    op.create_index('ix_education_curriculum_imports_owner_id','education_curriculum_imports',['owner_id'])

def downgrade():
    if op.get_context().as_sql:raise RuntimeError('A live data check is required.')
    if op.get_bind().scalar(sa.text('SELECT EXISTS(SELECT 1 FROM education_curriculum_imports LIMIT 1)')):
        raise RuntimeError('Import history exists. Keep the schema and restore application sources only.')
    if op.get_bind().scalar(sa.text('SELECT EXISTS(SELECT 1 FROM education_curriculum_version_lines GROUP BY version_id,subject_id HAVING count(*)>1)')):
        raise RuntimeError('A subject is used in multiple components. Keep the new constraint.')
    with op.batch_alter_table('education_curriculum_version_lines')as batch:
        batch.drop_constraint('uq_edu_cvl_subject_component',type_='unique')
        batch.create_unique_constraint('uq_edu_cvl_subject',['version_id','subject_id'])
    op.drop_index('ix_education_curriculum_imports_owner_id',table_name='education_curriculum_imports')
    op.drop_table('education_curriculum_imports')
