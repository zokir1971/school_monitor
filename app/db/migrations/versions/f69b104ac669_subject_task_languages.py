"""Allow English task payloads in reusable sets and their executions."""
from alembic import op

revision = 'f69b104ac669'
down_revision = 'f68b104ac668'
branch_labels = None
depends_on = None

CONSTRAINTS = (
    ('assessment_work_plans', 'ck_work_plan_language', "language_policy IN ('auto','kk','ru','en','both')"),
    ('assessment_work_participants', 'ck_work_participant_values', "language IN ('kk','ru','en') AND variant_no BETWEEN 1 AND 10"),
    ('assessments', 'ck_assessment_diagnostic_context', "(diagnostic_subject_id IS NULL AND diagnostic_variant IS NULL AND diagnostic_language IS NULL) OR (diagnostic_subject_id IS NOT NULL AND diagnostic_variant IS NOT NULL AND diagnostic_language IS NOT NULL AND diagnostic_variant > 0 AND diagnostic_language IN ('ru','kk','en'))"),
)


def upgrade():
    for table, name, expression in CONSTRAINTS:
        op.drop_constraint(name, table, type_='check')
        # Application naming convention prefixes check names. These names are
        # already complete and must not receive a second prefix.
        op.create_check_constraint(op.f(name), table, expression)


def downgrade():
    raise RuntimeError('English assessments may exist. Retain their language metadata; roll back sources without deleting data.')
