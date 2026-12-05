"""Distinguish methodological guides from orders without inventing approval dates."""
from alembic import op
import sqlalchemy as sa
revision = 'f64b104ac664'
down_revision = 'f63b104ac663'
branch_labels = None
depends_on = None

def upgrade():
    op.add_column('learning_objective_sources', sa.Column('source_kind', sa.String(32), server_default='order', nullable=False))
    op.add_column('learning_objective_sources', sa.Column('publisher_kz', sa.Text(), nullable=True))
    op.add_column('learning_objective_sources', sa.Column('publisher_ru', sa.Text(), nullable=True))
    op.add_column('learning_objective_sources', sa.Column('academic_year_start', sa.Integer(), nullable=True))
    op.alter_column('learning_objective_sources', 'order_number', existing_type=sa.String(100), nullable=True)
    op.alter_column('learning_objective_sources', 'order_date', existing_type=sa.Date(), nullable=True)
    op.alter_column('learning_objective_sources', 'edition_date', existing_type=sa.Date(), nullable=True)
    op.create_check_constraint('ck_lo_source_kind', 'learning_objective_sources', "source_kind IN ('order','methodological_guide')")
    op.create_check_constraint('ck_lo_source_order_metadata', 'learning_objective_sources', "source_kind <> 'order' OR (order_number IS NOT NULL AND btrim(order_number) <> '' AND order_date IS NOT NULL AND edition_date IS NOT NULL)")
    op.create_check_constraint('ck_lo_source_academic_year', 'learning_objective_sources', 'academic_year_start IS NULL OR academic_year_start BETWEEN 2000 AND 2200')

def downgrade():
    if op.get_context().as_sql:
        raise RuntimeError('Run online to verify that no methodological source metadata would be lost.')
    used = op.get_bind().execute(sa.text("SELECT 1 FROM learning_objective_sources WHERE source_kind <> 'order' OR order_number IS NULL OR order_date IS NULL OR edition_date IS NULL OR publisher_kz IS NOT NULL OR publisher_ru IS NOT NULL OR academic_year_start IS NOT NULL LIMIT 1")).first()
    if used:
        raise RuntimeError('Methodological source metadata exists; retain migration and prepare a data-preserving rollback.')
    for name in ('ck_lo_source_academic_year', 'ck_lo_source_order_metadata', 'ck_lo_source_kind'):
        op.drop_constraint(name, 'learning_objective_sources', type_='check')
    for name, typ in [('order_number', sa.String(100)), ('order_date', sa.Date()), ('edition_date', sa.Date())]:
        op.alter_column('learning_objective_sources', name, existing_type=typ, nullable=False)
    for name in ('academic_year_start', 'publisher_ru', 'publisher_kz', 'source_kind'):
        op.drop_column('learning_objective_sources', name)
