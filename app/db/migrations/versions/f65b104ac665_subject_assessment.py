"""Independent subject eligibility for NEW assessments; historical data retained."""
from alembic import op
import sqlalchemy as sa
import re

revision = 'f65b104ac665'
down_revision = 'f64b104ac664'
branch_labels = None
depends_on = None

# Frozen, explicit initial policy. Never import mutable application dictionaries.
CODES = frozenset('''kazakh_language kazakh_literature kazakh_language_t2
russian_language russian_literature kazakh_language_literature russian_language_literature
kz_combined ru_combined native_language_uz native_literature_uz native_language_ug native_literature_ug
native_language_tg native_literature_tg foreign_language second_foreign_language
english english_language german french mathematics algebra geometry geometriya
algebra_and_analysis algebra_and_calculus informatics informatics_ai digital_literacy
digital_literacy_ai natural_science geography physics chemistry biology
history_kazakhstan kazakhstan_history world_history law_basics world_knowledge'''.split())
NAMES = '''казахский язык|казахская литература|казахский язык и литература|казахский язык (я2)|қазақ тілі|қазақ әдебиеті|қазақ тілі мен әдебиеті|қазақ тілі(т2)|қазақ тілі (т2)
русский язык|русская литература|русский язык и литература|орыс тілі|орыс әдебиеті|орыс тілі мен әдебиеті
узбекский язык|узбекская литература|узбекский язык и литература|өзбек тілі|өзбек әдебиеті|өзбек тілі мен әдебиеті
уйгурский язык|уйгурская литература|уйгурский язык и литература|ұйғыр тілі|ұйғыр әдебиеті|ұйғыр тілі мен әдебиеті
таджикский язык|таджикская литература|таджикский язык и литература|тәжік тілі|тәжік әдебиеті|тәжік тілі мен әдебиеті
иностранный язык|второй иностранный язык|английский язык|немецкий язык|французский язык|шетел тілі|шет тілі|шетел тілі (екінші)|екінші шетел тілі|ағылшын тілі|неміс тілі|француз тілі
математика|алгебра|геометрия|алгебра и начала анализа|алгебра и начало анализа|алгебра және анализ бастамалары
информатика|информатика и ии|информатика и искусственный интеллект|информатика және жи|информатика және жасанды интеллект
цифровая грамотность|цифровая грамотность и ии|цифровая грамотность и искусственный интеллект|цифрлық сауаттылық|цыфрлық сауаттылық|цифрлық сауаттылық және жи|цыфрлық сауаттылық және жи|цифрлық сауаттылық және жасанды интеллект
естествознание|жаратылыстану|география|физика|химия|биология|история казахстана|қазақстан тарихы|всемирная история|дүниежүзі тарихы|основы права|құқық негіздері|познание мира|дүниетану'''

def normal(value):
    return re.sub(r'\s+', ' ', str(value or '').replace('ё', 'е').casefold()).strip()

INITIAL_NAMES = frozenset(normal(n) for n in NAMES.replace('\n', '|').split('|') if n)

def initially_enabled(code, name_kz, name_ru):
    return normal(code) in CODES or bool({normal(name_kz), normal(name_ru)} & INITIAL_NAMES)

def upgrade():
    if op.get_context().as_sql:
        # Full Python name normalization cannot be reproduced by an offline SQL dump.
        raise RuntimeError('Run this migration online to seed the explicit initial assessment subject list.')
    op.add_column('subjects', sa.Column('assessment_enabled', sa.Boolean(), server_default=sa.false(), nullable=False))
    table = sa.table('subjects', sa.column('id', sa.Integer), sa.column('code', sa.String),
                     sa.column('name_kz', sa.String), sa.column('name_ru', sa.String),
                     sa.column('assessment_enabled', sa.Boolean))
    rows = op.get_bind().execute(sa.select(table.c.id, table.c.code, table.c.name_kz, table.c.name_ru)).mappings()
    enabled = [r['id'] for r in rows if initially_enabled(r['code'], r['name_kz'], r['name_ru'])]
    if enabled:
        op.get_bind().execute(table.update().where(table.c.id.in_(enabled)).values(assessment_enabled=True))

def downgrade():
    raise RuntimeError('Retain this column and its configured flags. Roll back application sources only; dropping subject settings requires a separate reviewed data backup.')
