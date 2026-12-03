"""Scope subject availability to a normative version; retain all legacy rule IDs."""
from alembic import op
import sqlalchemy as sa
revision='f53b104ac653'
down_revision='f52b104ac652'
branch_labels=None
depends_on=None

def upgrade():
    with op.batch_alter_table('curriculum_subject_rules')as b:
        b.add_column(sa.Column('curriculum_version_id',sa.Integer(),nullable=True))
        b.create_foreign_key('fk_curriculum_rule_version','education_curriculum_versions',['curriculum_version_id'],['id'],ondelete='RESTRICT')
        b.drop_constraint('uq_curriculum_subject_context',type_='unique')
        b.create_unique_constraint('uq_curriculum_version_subject_context',['curriculum_version_id','instruction_language','grade_level','education_track','subject_id'])
    op.create_index('uq_curriculum_global_subject_context','curriculum_subject_rules',['instruction_language','grade_level','education_track','subject_id'],unique=True,postgresql_where=sa.text('curriculum_version_id IS NULL'),sqlite_where=sa.text('curriculum_version_id IS NULL'))
    op.create_index('ix_curriculum_subject_rules_curriculum_version_id','curriculum_subject_rules',['curriculum_version_id'])

def downgrade():
    if op.get_context().as_sql:raise RuntimeError('Live reference-data check required')
    if op.get_bind().scalar(sa.text('SELECT EXISTS(SELECT 1 FROM curriculum_subject_rules WHERE curriculum_version_id IS NOT NULL)')):
        raise RuntimeError('Version-specific rules exist. Keep the schema and restore sources only.')
    op.drop_index('ix_curriculum_subject_rules_curriculum_version_id',table_name='curriculum_subject_rules')
    op.drop_index('uq_curriculum_global_subject_context',table_name='curriculum_subject_rules')
    with op.batch_alter_table('curriculum_subject_rules')as b:
        b.drop_constraint('uq_curriculum_version_subject_context',type_='unique')
        b.drop_constraint('fk_curriculum_rule_version',type_='foreignkey')
        b.drop_column('curriculum_version_id')
        b.create_unique_constraint('uq_curriculum_subject_context',['instruction_language','grade_level','education_track','subject_id'])
