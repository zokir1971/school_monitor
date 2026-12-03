"""School-owned MO subject membership; existing rules, MOs and roles are retained."""
from alembic import op
import sqlalchemy as sa
revision='f60b104ac660'
down_revision='f59b104ac659'
branch_labels=None
depends_on=None

def upgrade():
    with op.batch_alter_table('school_method_associations')as b:b.create_unique_constraint('uq_school_mo_id_school',['id','school_id'])
    op.create_table('school_method_association_subjects',sa.Column('id',sa.Integer(),primary_key=True),sa.Column('school_id',sa.Integer(),sa.ForeignKey('schools.id',ondelete='RESTRICT'),nullable=False),sa.Column('subject_id',sa.Integer(),sa.ForeignKey('subjects.id',ondelete='RESTRICT'),nullable=False),sa.Column('association_id',sa.Integer(),nullable=False),sa.ForeignKeyConstraint(['association_id','school_id'],['school_method_associations.id','school_method_associations.school_id'],name='fk_school_mo_subject_owner',ondelete='RESTRICT'),sa.Column('is_active',sa.Boolean(),nullable=False),sa.Column('assigned_by',sa.Integer(),sa.ForeignKey('users.id',ondelete='RESTRICT'),nullable=False),sa.Column('assigned_at',sa.DateTime(timezone=True),server_default=sa.func.now(),nullable=False),sa.Column('ended_at',sa.DateTime(timezone=True),nullable=True))
    op.create_index('uq_school_mo_subject_active','school_method_association_subjects',['school_id','subject_id'],unique=True,postgresql_where=sa.text('is_active'),sqlite_where=sa.text('is_active'))

def downgrade():
    if op.get_context().as_sql:raise RuntimeError('Run downgrade online to check school MO data.')
    db=op.get_bind()
    if db.execute(sa.text('SELECT 1 FROM school_method_association_subjects LIMIT 1')).first()or db.execute(sa.text("SELECT 1 FROM school_method_associations WHERE code LIKE 'school\\_%' ESCAPE '\\' LIMIT 1")).first():raise RuntimeError('School MO subjects or custom MOs exist. Export/reconcile before downgrade.')
    op.drop_index('uq_school_mo_subject_active',table_name='school_method_association_subjects');op.drop_table('school_method_association_subjects')
    with op.batch_alter_table('school_method_associations')as b:b.drop_constraint('uq_school_mo_id_school',type_='unique')
